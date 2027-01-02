"""Products and their rate history (LLD-3 §2, §3, §6.1), in the caller's unit of work.

Every statement runs as app_rw under the business's row-level security, so a product
of another business simply isn't there (404). Writes lock the product row first: that
serialises rate adds (AC3-3), voids, edits, deletes and sales' mark_used (§8.1).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.business.interface import stock_since
from app.modules.refdata import value_on
from platform_common import audit
from platform_common.errors import Conflict, Deny, Invalid, Problems
from platform_common.ids import uuid7
from platform_common.paging import order_by
from platform_common.permissions import require_reason
from platform_common.uow import UnitOfWork

from . import checks
from .rates import RateRow, check_rate, live, parse_rate, rate_on

EDITABLE = ("code", "name", "hsn", "uqc", "sale_rate", "mrp", "barcode", "tax_category", "has_cess", "company")

_FIELDS = ("id", "code", "name", "hsn", "uqc", "sale_rate", "barcode", "tax_category", "has_cess", "status",
           "version", "price_needed", "mrp", "company")
_COLUMNS = ", ".join(_FIELDS) + ", first_used_at is not null as in_use"


@dataclass(frozen=True)
class Product:
    id: uuid.UUID
    code: str
    name: str
    hsn: str | None
    uqc: str
    sale_rate: Decimal
    barcode: str | None
    tax_category: str
    has_cess: bool
    status: str
    version: int
    price_needed: bool  # R2-M3: made from a purchase line, selling price per 1 qty not set yet
    mrp: Decimal | None  # display only (D-104): never feeds taxable value or tax
    company: str | None  # the company (brand) the business says it belongs to; None when not set
    in_use: bool


def _product(row) -> Product:
    return Product(*row[: len(_FIELDS) + 1])  # the fields, then in_use


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


def _me(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.user_id


def _get(uow: UnitOfWork, product_id: uuid.UUID, *, lock: bool = False) -> Product:
    row = uow.tx.execute(
        text(f"select {_COLUMNS} from catalog.products where id = :p and business_id = :b and status <> 'deleted'"
             + (" for update" if lock else "")),
        {"p": product_id, "b": _business(uow)},
    ).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, another business's, or deleted (§2.1)
    return _product(row)


def rate_rows(uow: UnitOfWork, product_id: uuid.UUID) -> list[RateRow]:
    return [
        RateRow(*r)
        for r in uow.tx.execute(
            text(
                "select r.id, r.rate, r.valid_from,"
                " exists (select 1 from catalog.product_rate_voids v where v.rate_id = r.id),"
                " coalesce((select c.action = 'confirm' from catalog.product_rate_confirmations c"
                "           where c.rate_id = r.id order by c.created_at desc, c.id desc limit 1), false)"
                " from catalog.product_rates r where r.product_id = :p and r.business_id = :b"
                " order by r.valid_from, r.created_at"
            ),
            {"p": product_id, "b": _business(uow)},
        )
    ]


def warnings(p: Product) -> list[dict]:
    """Shown on M8; none blocks a save (§4). A GST rate is the seller's own choice and carries no "confirmed with CA"
    mark any more (#832): what they enter is what goes on their invoices and returns."""
    out = []
    if p.hsn is None:
        out.append({"code": "hsn_missing", "field": "hsn", "message": "Missing HSN: add it before invoicing a buyer with a GSTIN; GSTR-1 needs it too"})
    if p.uqc == "OTH":
        out.append({"code": "uqc_other", "field": "uqc", "message": "Others (OTH): pick a specific unit from the GST list if one fits"})
    if p.has_cess:
        out.append({"code": "cess_not_supported", "field": "has_cess",
                    "message": "Products with cess can't go on an invoice yet"})
    if p.tax_category != "taxable":
        out.append({"code": "not_taxable", "field": "tax_category",
                    "message": "Only taxable products can go on a tax invoice for now"})
    return out


# --- Reads -------------------------------------------------------------------------


def get(uow: UnitOfWork, product_id: uuid.UUID) -> tuple[Product, list[RateRow], dict]:
    p = _get(uow, product_id)
    return p, rate_rows(uow, product_id), rate_origins(uow, product_id)


def rate_origins(uow: UnitOfWork, product_id: uuid.UUID) -> dict:
    """rate_id -> where the rate came from and when it was added, for the rate history (#832). Who added it is in the
    activity history (audit)."""
    return {
        rate_id: {"source": source, "added_at": at}
        for rate_id, source, at in uow.tx.execute(
            text("select r.id, r.source, r.created_at from catalog.product_rates r"
                 " where r.product_id = :p and r.business_id = :b"),
            {"p": product_id, "b": _business(uow)},
        )
    }


def _matching(uow: UnitOfWork, q: str | None, status: str, on: date,
              company: str | None = None, ids: list[uuid.UUID] | None = None) -> tuple[list[str], dict]:
    """The business's products that a search, a status and a company pick, as SQL conditions and their values. A
    company matches ignoring case; NO_COMPANY picks the products that have none yet."""
    where = ["p.business_id = :b", "p.status <> 'deleted'"]
    params: dict = {"b": _business(uow), "on": on}
    if ids is not None:  # #989: the ticked products
        where.append("p.id = any(:ids)")
        params["ids"] = list(ids)
    if company == NO_COMPANY:
        where.append("p.company is null")
    elif company is not None and company.strip():
        where.append("lower(p.company) = lower(:company)")
        params["company"] = company.strip()
    if status in ("active", "archived"):
        where.append("p.status = :status")
        params["status"] = status
    if q and q.strip():
        needle = q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append("(p.name ilike :frag or lower(p.code) like :prefix or lower(p.barcode) = :exact)")
        params.update(frag=f"%{needle}%", prefix=f"{needle}%", exact=q.strip().lower())
    return where, params


NO_COMPANY = checks.NO_COMPANY  # the list filter's "No company"

# What is in stock (#800): the product's movements made since stock was last turned on; zero while it is off, when the
# list leaves the column out.
_IN_STOCK = ("(select coalesce(sum(m.quantity), 0) from catalog.stock_movements m where m.product_id = p.id"
             " and m.business_id = p.business_id and m.created_at >= :since)")

# What the list can be sorted by (#796). A product with no GST rate in force sorts with the empty values.
_SORTS = {"name": "lower(p.name)", "company": "lower(p.company)", "hsn": "p.hsn", "unit": "p.uqc", "sale_rate": "p.sale_rate", "mrp": "p.mrp",
          "gst_rate": "cr.rate", "in_stock": _IN_STOCK}


def search(uow: UnitOfWork, *, q: str | None, status: str, filter_: str | None, on: date, limit: int,
           offset: int, sort: str | None = None,
           company: str | None = None,
           ids: list[uuid.UUID] | None = None) -> tuple[list[tuple[Product, dict | None, Decimal | None]], bool]:
    """Name fragment, code prefix or exact barcode (L3-10), the business's rows only; by code unless `sort` says
    otherwise. Each row comes with what is in stock, None while stock is off (#800)."""
    where, params = _matching(uow, q, status, on, company, ids)
    since = stock_since(uow.tx)
    params.update(limit=limit + 1, offset=offset, since=since)
    if filter_ == "no_hsn":
        where.append("p.hsn is null")
    elif filter_ == "price_needed":  # #800: was the Stock page's "Price needed" view
        where.append("p.price_needed")
    rows = uow.tx.execute(
        text(
            f"select {', '.join('p.' + c for c in _FIELDS)},"
            " p.first_used_at is not null, cr.rate as cr_rate, cr.rate_id as cr_rate_id,"
            " cr.valid_from as cr_valid_from,"
            f" {_IN_STOCK} as in_stock"
            " from catalog.products p left join catalog.current_rates(:on) cr on cr.product_id = p.id"
            f" where {' and '.join(where)} order by {order_by(sort, _SORTS, 'lower(p.code), p.id')}"
            " limit :limit offset :offset"
        ),
        params,
    ).all()
    more = len(rows) > limit
    items = []
    for r in rows[:limit]:
        rate = None if r.cr_rate_id is None else {
            "rate": r.cr_rate, "rate_id": r.cr_rate_id, "valid_from": r.cr_valid_from}
        items.append((_product(r), rate, None if since is None else r.in_stock))
    return items, more


def counts(uow: UnitOfWork, *, q: str | None, status: str, on: date, company: str | None = None) -> dict[str, int]:
    """How many of the business's products match the search, and how many of those lack an HSN or a price (#737: the
    count beside the title and in the filter chips). The same conditions as search(), without the page."""
    where, params = _matching(uow, q, status, on, company)
    row = uow.tx.execute(
        text(
            "select count(*) as total,"
            " count(*) filter (where p.hsn is null) as no_hsn,"
            " count(*) filter (where p.price_needed) as price_needed"
            f" from catalog.products p where {' and '.join(where)}"
        ),
        params,
    ).one()
    return {"all": row.total, "no_hsn": row.no_hsn, "price_needed": row.price_needed}


def companies(uow: UnitOfWork) -> list[tuple[str, int]]:
    """Every company the business's products name (not deleted), with how many products each has, by name. Names
    that differ only in case are one company, shown as most of its products spell it."""
    rows = uow.tx.execute(
        text("select mode() within group (order by company), count(*) from catalog.products"
             " where business_id = :b and status <> 'deleted' and company is not null"
             " group by lower(company) order by lower(company)"),
        {"b": _business(uow)},
    ).all()
    return [(r[0], r[1]) for r in rows]


COMPANY_SET_MAX = 200  # products one "Set company" may change at once
_WORD = "0-9a-z"  # a company name counts in a product name only as a whole word


def company_suggestions(uow: UnitOfWork) -> list[tuple[Product, str]]:
    """Products with no company whose own name holds the name of a company the business already uses, as a whole word
    ("Molecule Hair Oil 100 ml" and Molecule), for the user to confirm: never set by itself. A name that holds two
    companies is left out rather than guessed. At most COMPANY_SET_MAX; the rest follow once these are settled."""
    names = [n for n, _ in companies(uow)]
    if not names:
        return []
    found = [(n, re.compile(rf"(?<![{_WORD}]){re.escape(n.casefold())}(?![{_WORD}])")) for n in names]
    rows = uow.tx.execute(
        text(f"select {_COLUMNS} from catalog.products where business_id = :b and status = 'active'"
             " and company is null order by code"),
        {"b": _business(uow)},
    ).all()
    out: list[tuple[Product, str]] = []
    for r in rows:
        name = r._mapping["name"].casefold()
        hits = [n for n, pattern in found if pattern.search(name)]
        if len(hits) == 1:
            out.append((_product(r), hits[0]))
            if len(out) == COMPANY_SET_MAX:
                break
    return out


def set_company(uow: UnitOfWork, product_ids: list[uuid.UUID], raw: str | None) -> int:
    """One company (or none) for several products at once: all or none. Each product is locked and its version
    bumped, as an edit is, so a form opened earlier on one of them is told it changed. Returns how many changed."""
    value = checks.company(raw)
    ids = sorted(set(product_ids))  # locked in id order, so two overlapping lists can't wait on each other
    if not ids or len(ids) > COMPANY_SET_MAX:
        raise Invalid("product_ids_invalid", f"Tick between 1 and {COMPANY_SET_MAX} products", field="product_ids")
    changed = 0
    for pid in ids:
        p = _get(uow, pid, lock=True)  # 404 for one that isn't this business's: nothing is changed
        if p.company == value:
            continue
        uow.tx.execute(
            text("update catalog.products set company = :c, version = version + 1, updated_at = now(),"
                 " updated_by = :me where id = :p and business_id = :b"),
            {"c": value, "me": _me(uow), "p": pid, "b": _business(uow)},
        )
        audit.record(uow, "product.updated", "product", pid, data={"code": p.code, "fields": ["company"]})
        changed += 1
    return changed


# --- Writes ------------------------------------------------------------------------


def _unique_violation(exc: IntegrityError) -> Invalid | None:
    constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
    if constraint == "products_code_uq":
        return Invalid("code_taken", "Another product already uses this code", field="code")
    if constraint == "products_barcode_uq":
        return Invalid("barcode_taken", "Another active product already uses this barcode", field="barcode")
    return None


def _write(uow: UnitOfWork, sql: str, params: dict):
    """Run a write in a savepoint, turning the two unique indexes into 422s."""
    try:
        with uow.tx.begin_nested():
            return uow.tx.execute(text(sql), params)
    except IntegrityError as exc:
        mapped = _unique_violation(exc)
        if mapped is None:
            raise
        raise mapped from None


def MRP_REQUIRED() -> Invalid:  # noqa: N802 (a fresh error each time, named like the constant it stands for)
    return Invalid("mrp_required", "Enter the MRP, the price per unit with GST included", field="mrp",
                   fix="Enter the MRP, the price per unit with GST included")


def _has_cess(value):
    if not isinstance(value, bool):  # null would quietly clear cess (and its block)
        raise Invalid("has_cess_invalid", "Say true or false", field="has_cess")
    return value


def _check_fields(uow: UnitOfWork, fields: dict, today: date, found: Problems) -> dict:
    """Each field's check; a field that fails is left out and its problem kept in `found`, so one answer can name
    every bad field (#837)."""
    tx = uow.tx
    run = {
        "code": lambda v: checks.code(tx, v, today),
        "name": checks.name,
        "hsn": lambda v: checks.hsn(tx, v, today),
        "uqc": lambda v: checks.uqc(tx, v, today),
        "sale_rate": checks.sale_rate,
        "mrp": checks.mrp,
        "barcode": checks.barcode,
        "tax_category": checks.tax_category,
        "has_cess": _has_cess,
        "company": checks.company,
    }
    out = {}
    for key, value in fields.items():
        if key in run:
            before = len(found.found)
            checked = found.check(run[key], value)
            if len(found.found) == before:
                out[key] = checked
    return out


def _check_new_rate(uow: UnitOfWork, rate: dict, today: date) -> Decimal:
    value = parse_rate(rate["rate"])
    check_rate(uow.tx, value, rate["valid_from"], today)
    return value


def _insert_rate(uow: UnitOfWork, product_id: uuid.UUID, rate: Decimal, valid_from: date) -> uuid.UUID:
    rate_id = uuid7()
    uow.tx.execute(
        text(
            "insert into catalog.product_rates (id, business_id, product_id, rate, valid_from, source, created_by)"
            " values (:id, :b, :p, :r, :f, 'manual', :me)"
        ),
        {"id": rate_id, "b": _business(uow), "p": product_id, "r": rate, "f": valid_from, "me": _me(uow)},
    )
    return rate_id


def create(uow: UnitOfWork, body: dict, today: date, *, mrp_required: bool = False) -> uuid.UUID:
    """`mrp_required`: a product typed in by a person always has its MRP (D-107); checked with the other fields so
    one answer names them all (#837)."""
    found = Problems()
    fields = _check_fields(uow, {k: body.get(k) for k in EDITABLE}, today, found)
    if mrp_required and fields.get("mrp") is None and not found.has("mrp"):
        found.add(MRP_REQUIRED())
    rate = body.get("rate")
    value = None
    if fields.get("tax_category") == "taxable":
        # One rule, with or without cess [RM43-8]; the app never fills a rate (AC3-4).
        if rate is None:
            found.add(Invalid("rate_required", "A taxable product needs its GST rate and the date it applies from",
                              field="rate"))
        else:
            value = found.check(_check_new_rate, uow, rate, today)
    elif rate is not None and "tax_category" in fields:
        found.add(Invalid("rate_not_allowed", "Exempt, nil-rated and non-GST products have no GST rate", field="rate"))
    found.raise_if_any()
    product_id = uuid7()
    _write(
        uow,
        "insert into catalog.products (id, business_id, code, name, hsn, uqc, sale_rate, mrp, barcode,"
        " tax_category, has_cess, company, created_by, updated_by) values (:id, :b, :code, :name, :hsn, :uqc,"
        " :sale_rate, :mrp, :barcode, :tax_category, :has_cess, :company, :me, :me)",
        {"id": product_id, "b": _business(uow), "me": _me(uow), "company": None, **fields},
    )
    audit.record(uow, "product.created", "product", product_id, data={"code": fields["code"]})
    if rate is not None:
        rate_id = _insert_rate(uow, product_id, value, rate["valid_from"])
        audit.record(uow, "product.rate_added", "product", product_id,
                     data={"rate_id": str(rate_id), "rate": f"{value.normalize():f}",
                           "valid_from": rate["valid_from"].isoformat()})
    return product_id


def _check_version(p: Product, if_match: int | None) -> None:
    if if_match is None:
        raise Invalid("if_match_required", "Send the version you edited as If-Match", field="If-Match")
    if p.version != if_match:
        raise Conflict("stale_record", "Someone changed this product since you opened it",
                       fix="Reload it and make your change again")


def update(uow: UnitOfWork, product_id: uuid.UUID, changes: dict, if_match: int | None, today: date) -> None:
    p = _get(uow, product_id, lock=True)
    _check_version(p, if_match)
    found = Problems()
    fields = _check_fields(uow, {k: v for k, v in changes.items() if k in EDITABLE}, today, found)
    found.raise_if_any()
    rate = changes.get("rate")
    moves = "tax_category" in fields and (fields["tax_category"] == "taxable") != (p.tax_category == "taxable")
    if moves and p.in_use:
        # Issued invoices carry this product's treatment; changing it under them is not guessed.
        raise Invalid("tax_category_locked", "This product is on invoices, so it can't move between taxable and"
                      " not taxable", field="tax_category", fix="Create a new product with the right category")
    if moves and fields["tax_category"] == "taxable":
        # A product never invoiced may become taxable, with its rate in the same request:
        # the app never fills a rate (AC3-4), as on create.
        if rate is None:
            raise Invalid("rate_required", "A taxable product needs its GST rate and the date it applies from",
                          field="rate")
        value = parse_rate(rate["rate"])
        check_rate(uow.tx, value, rate["valid_from"], today)
    elif rate is not None:
        raise Invalid("rate_not_allowed", "Send a rate only when a product becomes taxable; add later rates"
                      " from its rate history", field="rate")
    if "sale_rate" in fields and p.price_needed:
        fields["price_needed"] = False  # the business has now named the selling price (R2-M3)
    changed = {k: v for k, v in fields.items() if getattr(p, k) != v}
    if not changed:
        return
    sets = ", ".join(f"{k} = :{k}" for k in changed)
    _write(
        uow,
        f"update catalog.products set {sets}, version = version + 1, updated_at = now(), updated_by = :me"
        " where id = :p and business_id = :b",
        {**changed, "me": _me(uow), "p": product_id, "b": _business(uow)},
    )
    audit.record(uow, "product.updated", "product", product_id,
                 data={"code": changed.get("code", p.code), "fields": sorted(changed)})
    if moves:
        _move_rates(uow, product_id, fields["tax_category"], rate)


def _move_rates(uow: UnitOfWork, product_id: uuid.UUID, category: str, rate: dict | None) -> None:
    """A never-invoiced product changed sides. Becoming taxable adds the rate the request
    named; leaving it voids each live rate (kept, with the reason, never deleted), so no
    rate is read for a product that has none and none comes back if it turns taxable again."""
    if category == "taxable":
        value = parse_rate(rate["rate"])
        if any(r.valid_from == rate["valid_from"] for r in live(rate_rows(uow, product_id))):
            raise Conflict("rate_exists_on_date", f"This product already has a rate from {rate['valid_from']:%d-%m-%Y}",
                           fix="Choose another date")
        rate_id = _insert_rate(uow, product_id, value, rate["valid_from"])
        audit.record(uow, "product.rate_added", "product", product_id,
                     data={"rate_id": str(rate_id), "rate": f"{value.normalize():f}",
                           "valid_from": rate["valid_from"].isoformat()})
        return
    reason = f"Product changed to {category.replace('_', '-')}"
    for r in live(rate_rows(uow, product_id)):
        uow.tx.execute(
            text("insert into catalog.product_rate_voids (rate_id, business_id, reason, created_by)"
                 " values (:r, :b, :reason, :me)"),
            {"r": r.id, "b": _business(uow), "reason": reason, "me": _me(uow)},
        )
        audit.record(uow, "product.rate_voided", "product", product_id, reason=reason,
                     data={"rate_id": str(r.id), "rate": f"{r.rate.normalize():f}", "valid_from": r.valid_from.isoformat()})


def set_archived(uow: UnitOfWork, product_id: uuid.UUID, archived: bool) -> None:
    """No If-Match [RM43-7]: idempotent, changes only status, and bumps version."""
    p = _get(uow, product_id, lock=True)
    target = "archived" if archived else "active"
    if p.status == target:
        return
    _write(
        uow,
        "update catalog.products set status = :s, version = version + 1, updated_at = now(), updated_by = :me"
        " where id = :p and business_id = :b",
        {"s": target, "me": _me(uow), "p": product_id, "b": _business(uow)},
    )
    audit.record(uow, "product.archived" if archived else "product.unarchived", "product", product_id,
                 data={"code": p.code})


def delete(uow: UnitOfWork, product_id: uuid.UUID, if_match: int | None) -> None:
    """A soft delete while never used [RM43-1, RM43-4]: one statement, so finalize's
    mark_used and this serialise on the row lock."""
    if if_match is None:
        raise Invalid("if_match_required", "Send the version you saw as If-Match", field="If-Match")
    done = uow.tx.execute(
        text(
            "update catalog.products set status = 'deleted', version = version + 1, updated_at = now(),"
            " updated_by = :me where id = :p and business_id = :b and version = :v and first_used_at is null"
            " and status <> 'deleted' returning code"
        ),
        {"me": _me(uow), "p": product_id, "b": _business(uow), "v": if_match},
    ).one_or_none()
    if done is None:
        p = _get(uow, product_id)  # 404 if gone
        if p.in_use:
            raise Conflict("product_in_use", "This product is on invoices, so it can be archived but not deleted",
                           fix="Archive it instead")
        _check_version(p, if_match)
        raise RuntimeError("delete matched no row for an unused, current product")
    audit.record(uow, "product.deleted", "product", product_id, data={"code": done.code})


def add_rate(uow: UnitOfWork, product_id: uuid.UUID, raw_rate: str, valid_from: date, today: date) -> uuid.UUID:
    p = _get(uow, product_id, lock=True)
    if p.tax_category != "taxable":
        raise Invalid("rate_not_allowed", "Exempt, nil-rated and non-GST products have no GST rate", field="rate")
    value = parse_rate(raw_rate)
    check_rate(uow.tx, value, valid_from, today)
    # Live valid_from are unique per product; the voids table hides from a unique index,
    # so the rule is checked here, under the product's lock (§3, AC3-3).
    if any(r.valid_from == valid_from for r in live(rate_rows(uow, product_id))):
        raise Conflict("rate_exists_on_date", f"This product already has a rate from {valid_from:%d-%m-%Y}",
                       fix="Void that rate first if it was wrong")
    rate_id = _insert_rate(uow, product_id, value, valid_from)
    _bump(uow, product_id)
    audit.record(uow, "product.rate_added", "product", product_id,
                 data={"rate_id": str(rate_id), "rate": f"{value.normalize():f}", "valid_from": valid_from.isoformat()})
    return rate_id


def _bump(uow: UnitOfWork, product_id: uuid.UUID) -> None:
    """A rate add or void changes the product as an edit started earlier saw it (L3-9)."""
    uow.tx.execute(
        text("update catalog.products set version = version + 1, updated_at = now(), updated_by = :me"
             " where id = :p and business_id = :b"),
        {"me": _me(uow), "p": product_id, "b": _business(uow)},
    )


def _rate(uow: UnitOfWork, product_id: uuid.UUID, rate_id: uuid.UUID) -> RateRow:
    for r in rate_rows(uow, product_id):
        if r.id == rate_id:
            return r
    raise Deny("not_found")


def void_rate(uow: UnitOfWork, product_id: uuid.UUID, rate_id: uuid.UUID, reason: str | None) -> None:
    _get(uow, product_id, lock=True)
    reason = require_reason("product.rate_voided", reason)
    rows = rate_rows(uow, product_id)
    target = _rate(uow, product_id, rate_id)
    if target.voided:
        raise Conflict("rate_already_voided", "This rate is already voided")
    if len(live(rows)) == 1:
        raise Conflict("last_rate", "A taxable product needs at least one rate",
                       fix="Add the correct rate first, then void this one")
    uow.tx.execute(
        text("insert into catalog.product_rate_voids (rate_id, business_id, reason, created_by)"
             " values (:r, :b, :reason, :me)"),
        {"r": rate_id, "b": _business(uow), "reason": reason, "me": _me(uow)},
    )
    _bump(uow, product_id)
    audit.record(uow, "product.rate_voided", "product", product_id, reason=reason,
                 data={"rate_id": str(rate_id), "rate": f"{target.rate.normalize():f}",
                       "valid_from": target.valid_from.isoformat()})


def current(uow: UnitOfWork, product_id: uuid.UUID, on: date):
    """The rate on `on` with its warning flag, or None (AC3-1)."""
    days = int(value_on(uow.tx, "catalog.rate_change_warning_days", on))
    return rate_on(rate_rows(uow, product_id), on, days)

