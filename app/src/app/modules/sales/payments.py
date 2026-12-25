"""Payments received against issued invoices, money owed, and the UPI details on invoices (#599, docs/PAYMENTS.md).

Off until refdata `payments.enabled` is true (D-137): the routes answer 404, finalize copies no UPI details and the
PDF prints no QR. A payment is a business record beside the invoice, never a ledger posting, and nothing in GST
filing reads it (CLAUDE.md rules 9 and 11).

- Balance due = invoice total + its debit notes - its credit notes - its payments not removed (P-2). Decimal only.
- A payment is never more than the balance due (P-3), never on a credit or debit note (P-1) or a cancelled invoice
  (P-5), dated neither in the future nor before the invoice (P-4).
- Payments are insert-only; removing one writes a removal row with the reason (P-6).
- Recording, removing, credit notes and cancel all take the invoice's one advisory lock (`cn:<invoice id>`), so two
  payments made at once can't overpay and a cancel can't slip past a payment (P-7).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.modules.catalog.interface import customer_names
from app.modules.refdata import RefdataMissing, value_on
from platform_common import audit
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

FLAG = "payments.enabled"
MODES = {
    "cash": "Cash",
    "upi": "UPI",
    "bank_transfer": "Bank transfer",
    "cheque": "Cheque",
    "card": "Card",
    "other": "Other",
}
# NPCI's VPA shape as banks accept it: a handle of letters, digits, dot, hyphen or underscore, then @ and the PSP.
UPI_ID = re.compile(r"[A-Za-z0-9._-]{2,190}@[A-Za-z][A-Za-z0-9]{1,63}")
_AMOUNT = re.compile(r"[0-9]{1,15}(\.[0-9]{1,2})?")
AGE_BUCKETS = ("not_due", "d1_30", "d31_60", "d61_90", "d90_plus")
CENT = Decimal("0.01")
ZERO = CENT - CENT  # 0.00


def enabled(tx, today: date) -> bool:
    """The switch. No row on `today` counts as off."""
    try:
        return value_on(tx, FLAG, today) is True
    except RefdataMissing:
        return False


def _business(uow: UnitOfWork) -> uuid.UUID:
    b = uow.principal.business_id
    assert b is not None
    return b


def _lock(tx, document_id: uuid.UUID) -> None:
    """The invoice's lock, shared with credit notes, debit notes and cancel (notes.py, cancel.py)."""
    tx.execute(text("select pg_advisory_xact_lock(hashtextextended('cn:' || :d, 0))"), {"d": str(document_id)})


# --- settings ---------------------------------------------------------------------------------------------------------


def get_settings(tx, business_id: uuid.UUID) -> dict:
    row = tx.execute(
        text("select upi_id, upi_name, version from sales.payment_settings where business_id = :b"), {"b": business_id}
    ).one_or_none()
    if row is None:
        return {"upi_id": None, "upi_name": None, "version": 0}
    return {"upi_id": row.upi_id, "upi_name": row.upi_name, "version": row.version}


def put_settings(uow: UnitOfWork, body: dict) -> dict:
    """Saves the UPI ID and payee name (U-1). `version` is the one the user saw (0 before the first save)."""
    tx, b = uow.tx, _business(uow)
    upi_id = (body.get("upi_id") or "").strip() or None
    upi_name = (body.get("upi_name") or "").strip() or None
    if upi_id is not None and not UPI_ID.fullmatch(upi_id):
        raise Invalid("upi_id_invalid", "Enter a UPI ID like yourname@bank", field="upi_id")
    if upi_name is not None and len(upi_name) > 100:
        raise Invalid("upi_name_too_long", "Enter a name of up to 100 characters", field="upi_name")
    if upi_id is not None and upi_name is None:
        raise Invalid("upi_name_required", "Enter the name the buyer sees when paying", field="upi_name")
    stale = Conflict("stale_record", "Someone changed the payment settings since you opened them",
                     fix="Reload them and make your change again")
    current = tx.execute(
        text("select version from sales.payment_settings where business_id = :b for update"), {"b": b}
    ).scalar_one_or_none()
    if (current or 0) != body.get("version"):
        raise stale
    me = uow.principal.user_id
    if current is None:
        # Two first saves at once: the second finds the row the first inserted and is told to reload, never a 500.
        made = tx.execute(
            text("insert into sales.payment_settings (business_id, upi_id, upi_name, updated_by)"
                 " values (:b, :u, :n, :me) on conflict (business_id) do nothing returning version"),
            {"b": b, "u": upi_id, "n": upi_name, "me": me},
        ).scalar_one_or_none()
        if made is None:
            raise stale
    else:
        tx.execute(
            text("update sales.payment_settings set upi_id = :u, upi_name = :n, version = version + 1,"
                 " updated_by = :me, updated_at = now() where business_id = :b"),
            {"b": b, "u": upi_id, "n": upi_name, "me": me},
        )
    audit.record(uow, "payments.settings_saved", "business", b, data={"upi_set": upi_id is not None})
    return get_settings(tx, b)


def print_upi(uow: UnitOfWork, today: date) -> dict:
    """What finalize adds to an invoice's print snapshot (U-2): `{"upi": {"id", "name"}}` while the switch is on and a
    UPI ID is saved, else nothing, so with the switch off the snapshot is exactly what it was."""
    tx, b = uow.tx, _business(uow)
    if not enabled(tx, today):
        return {}
    s = get_settings(tx, b)
    if s["upi_id"] is None:
        return {}
    return {"upi": {"id": s["upi_id"], "name": s["upi_name"]}}


# --- one invoice's money ---------------------------------------------------------------------------------------------

_INVOICES = """
select d.id, d.doc_number, d.doc_date, d.due_date, d.is_practice, d.customer_id, d.counterparty_name,
       d.counterparty_gstin, d.doc_total,
       coalesce((select sum(n.doc_total) from sales.documents n where n.business_id = d.business_id
                 and n.original_document_id = d.id and n.kind = 'credit_note'), 0) as credited,
       coalesce((select sum(n.doc_total) from sales.documents n where n.business_id = d.business_id
                 and n.original_document_id = d.id and n.kind = 'debit_note'), 0) as debited,
       coalesce((select sum(p.amount) from sales.payments p where p.business_id = d.business_id and p.document_id = d.id
                 and not exists (select 1 from sales.payment_removals r where r.payment_id = p.id
                                 and r.business_id = p.business_id)), 0) as received,
       exists (select 1 from sales.document_cancellations c where c.document_id = d.id
               and c.business_id = d.business_id) as cancelled
from sales.documents d
where d.business_id = :b and d.kind = 'invoice'
"""


@dataclass(frozen=True)
class InvoiceMoney:
    id: uuid.UUID
    doc_number: str
    doc_date: date
    due_on: date
    is_practice: bool
    customer_id: uuid.UUID | None
    customer_name: str | None
    customer_gstin: str | None
    total: Decimal
    credited: Decimal
    debited: Decimal
    received: Decimal
    cancelled: bool

    @property
    def balance(self) -> Decimal:
        if self.cancelled:
            return ZERO
        return (self.total + self.debited - self.credited - self.received).quantize(CENT)

    def status(self) -> str:
        if self.cancelled:
            return "cancelled"
        if self.balance < 0:
            return "overpaid"
        if self.balance == 0:
            return "paid"
        return "part_paid" if self.received > 0 else "unpaid"

    def overdue_days(self, today: date) -> int:
        return max((today - self.due_on).days, 0) if self.balance > 0 else 0


# InvoiceMoney's status as an order for the Issued invoices list (#796), most pressing first: overdue, unpaid, part paid,
# overpaid, paid; null for a note or a cancelled invoice, which show no status. Correlated to the outer query's `d`; binds :b and :today. The same rules as status() and
# overdue_days() below; a test holds the two together.
STATUS_RANK = f"""(select case when m.cancelled then null
        when m.balance < 0 then 4 when m.balance = 0 then 5
        when :today > m.due_on then 1 when m.received > 0 then 3 else 2 end
   from (select i.cancelled, i.received, coalesce(i.due_date, i.doc_date) as due_on,
                i.doc_total + i.debited - i.credited - i.received as balance
         from (select d.id as doc_id) k, lateral ({_INVOICES} and d.id = k.doc_id) i) m)"""


def _money(row) -> InvoiceMoney:
    return InvoiceMoney(
        id=row.id, doc_number=row.doc_number, doc_date=row.doc_date, due_on=row.due_date or row.doc_date,
        is_practice=row.is_practice, customer_id=row.customer_id, customer_name=row.counterparty_name,
        customer_gstin=row.counterparty_gstin, total=Decimal(row.doc_total), credited=Decimal(row.credited),
        debited=Decimal(row.debited), received=Decimal(row.received), cancelled=row.cancelled,
    )


def invoice_money(tx, business_id: uuid.UUID, document_id: uuid.UUID) -> InvoiceMoney:
    """One issued invoice's figures. A note, another business's document or an unknown id is a 404."""
    row = tx.execute(text(_INVOICES + " and d.id = :d"), {"b": business_id, "d": document_id}).one_or_none()
    if row is None:
        raise Deny("not_found")
    return _money(row)


def payment_statuses(tx, business_id: uuid.UUID, document_ids: list[uuid.UUID], today: date) -> dict[uuid.UUID, str]:
    """`paid`, `part_paid`, `unpaid`, `overdue`, `overpaid` or `cancelled` for each invoice among `document_ids`
    (notes are left out), for the Issued invoices list (O-4)."""
    if not document_ids:
        return {}
    rows = tx.execute(text(_INVOICES + " and d.id = any(:ids)"), {"b": business_id, "ids": list(document_ids)}).all()
    out = {}
    for r in rows:
        m = _money(r)
        out[m.id] = "overdue" if m.overdue_days(today) > 0 else m.status()
    return out


def _payments(tx, business_id: uuid.UUID, document_id: uuid.UUID) -> list[dict]:
    rows = tx.execute(
        text("select p.id, p.amount, p.received_on, p.mode, p.reference, p.note, p.recorded_at, r.reason, r.removed_at"
             " from sales.payments p left join sales.payment_removals r on r.payment_id = p.id"
             " and r.business_id = p.business_id"
             " where p.business_id = :b and p.document_id = :d order by p.received_on desc, p.recorded_at desc"),
        {"b": business_id, "d": document_id},
    ).all()
    return [{"id": r.id, "amount": Decimal(r.amount), "received_on": r.received_on, "mode": r.mode,
             "mode_label": MODES[r.mode], "reference": r.reference, "note": r.note, "recorded_at": r.recorded_at,
             "removed": r.removed_at is not None, "removed_reason": r.reason, "removed_at": r.removed_at} for r in rows]


def state(tx, business_id: uuid.UUID, document_id: uuid.UUID, today: date) -> dict:
    m = invoice_money(tx, business_id, document_id)
    return {"money": m, "today": today, "payments": _payments(tx, business_id, document_id)}


# --- record and remove -----------------------------------------------------------------------------------------------


def _amount(raw) -> Decimal:
    if not isinstance(raw, str) or not _AMOUNT.fullmatch(raw.strip()):
        raise Invalid("amount_invalid", "Enter the amount in rupees, like 1500 or 1500.50", field="amount")
    value = Decimal(raw.strip())
    if value <= 0:
        raise Invalid("amount_invalid", "Enter an amount more than 0", field="amount")
    return value


def _text(raw, field: str, limit: int, label: str) -> str | None:
    value = (raw or "").strip() or None
    if value is not None and len(value) > limit:
        raise Invalid(f"{field}_too_long", f"Enter a {label} of up to {limit} characters", field=field)
    return value


def record(uow: UnitOfWork, document_id: uuid.UUID, body: dict, today: date) -> dict:
    """Records one payment against the invoice and returns the invoice's money, or raises naming why it can't."""
    tx, b = uow.tx, _business(uow)
    invoice_money(tx, b, document_id)  # a 404 before the lock, for a note or another business's id
    amount = _amount(body.get("amount"))
    received_on = body.get("received_on") or today
    if isinstance(received_on, str):
        try:
            received_on = date.fromisoformat(received_on)
        except ValueError:
            raise Invalid("received_on_invalid", "Enter the date the money came in", field="received_on") from None
    mode = body.get("mode")
    if mode not in MODES:
        raise Invalid("mode_invalid", "Choose how the money was paid", field="mode")
    reference = _text(body.get("reference"), "reference", 60, "reference")
    note = _text(body.get("note"), "note", 300, "note")
    if received_on > today:
        raise Invalid("received_on_future", "The date can't be in the future", field="received_on")
    _lock(tx, document_id)
    m = invoice_money(tx, b, document_id)
    if received_on < m.doc_date:
        raise Invalid("received_on_before_invoice", "The date can't be before the invoice date", field="received_on")
    if m.cancelled:
        raise Conflict("invoice_cancelled", "This invoice is cancelled, so nothing is due on it")
    if amount > m.balance:
        if m.balance <= 0:
            raise Conflict("more_than_due", "Nothing is due on this invoice", field="amount")
        raise Conflict("more_than_due", f"That is more than the balance due of Rs {m.balance}", field="amount",
                       fix=f"Enter Rs {m.balance} or less")
    payment_id = uuid7()
    tx.execute(
        text("insert into sales.payments (id, business_id, document_id, amount, received_on, mode, reference, note,"
             " recorded_by) values (:id, :b, :d, :amount, :on, :mode, :ref, :note, :me)"),
        {"id": payment_id, "b": b, "d": document_id, "amount": amount, "on": received_on, "mode": mode,
         "ref": reference, "note": note, "me": uow.principal.user_id},
    )
    audit.record(uow, "payment.recorded", "document", document_id,
                 data={"payment_id": str(payment_id), "number": m.doc_number, "mode": mode,
                       "received_on": received_on.isoformat()})
    return state(tx, b, document_id, today)


def remove(uow: UnitOfWork, payment_id: uuid.UUID, body: dict, today: date) -> dict:
    """Removes a payment with a reason (P-6) and returns its invoice's money."""
    tx, b = uow.tx, _business(uow)
    reason = (body.get("reason") or "").strip()
    if not reason:
        raise Invalid("reason_required", "Say why you are removing this payment", field="reason")
    if len(reason) > 300:
        raise Invalid("reason_too_long", "Enter a reason of up to 300 characters", field="reason")
    row = tx.execute(
        text("select document_id, amount from sales.payments where id = :p and business_id = :b"),
        {"p": payment_id, "b": b},
    ).one_or_none()
    if row is None:
        raise Deny("not_found")
    _lock(tx, row.document_id)
    gone = tx.execute(
        text("select 1 from sales.payment_removals where payment_id = :p and business_id = :b"),
        {"p": payment_id, "b": b},
    ).first()
    if gone is not None:
        raise Conflict("already_removed", "This payment is already removed")
    tx.execute(
        text("insert into sales.payment_removals (payment_id, business_id, reason, removed_by)"
             " values (:p, :b, :r, :me)"),
        {"p": payment_id, "b": b, "r": reason, "me": uow.principal.user_id},
    )
    m = invoice_money(tx, b, row.document_id)
    audit.record(uow, "payment.removed", "document", row.document_id, reason=reason,
                 data={"payment_id": str(payment_id), "number": m.doc_number})
    return state(tx, b, row.document_id, today)


def has_active_payments(tx, business_id: uuid.UUID, document_id: uuid.UUID) -> bool:
    """For cancel (P-5): an invoice with money received on it is not cancelled until those payments are removed."""
    return tx.execute(
        text("select 1 from sales.payments p where p.business_id = :b and p.document_id = :d and not exists"
             " (select 1 from sales.payment_removals r where r.payment_id = p.id and r.business_id = p.business_id)"
             " limit 1"),
        {"b": business_id, "d": document_id},
    ).first() is not None


# --- money owed ------------------------------------------------------------------------------------------------------


def _bucket(days: int) -> str:
    if days <= 0:
        return "not_due"
    if days <= 30:
        return "d1_30"
    if days <= 60:
        return "d31_60"
    if days <= 90:
        return "d61_90"
    return "d90_plus"


def open_invoices(tx, business_id: uuid.UUID) -> list[InvoiceMoney]:
    """Every issued, not cancelled invoice with a balance due, oldest due first."""
    rows = tx.execute(text(_INVOICES + " order by d.doc_date, d.doc_number"), {"b": business_id}).all()
    found = [m for m in map(_money, rows) if m.balance > 0]
    return sorted(found, key=lambda m: (m.due_on, m.doc_date, m.doc_number))


# What Money owed can be sorted by (#796), as the screen shows it.
_OWED_SORTS = {"customer": lambda c: (c["name"] or "Cash sales").lower(), "open_invoices": lambda c: c["open_invoices"],
               "overdue": lambda c: (c["oldest_overdue_days"], c["overdue"]), "owed": lambda c: c["owed"]}


def receivables(tx, business_id: uuid.UUID, today: date, *, sort: str | None = None, limit: int | None = None,
                offset: int = 0) -> dict:
    """Totals, age buckets and one row per customer with a balance due (O-2). Cash sales with no customer are one row.
    Rows: most overdue first, then the most owed, or by `sort`. `limit` and `offset` pick a page of the rows only; the
    totals, buckets and `customer_count` always cover every customer."""
    buckets = dict.fromkeys(AGE_BUCKETS, ZERO)
    customers: dict[uuid.UUID | None, dict] = {}
    total = overdue = ZERO
    overdue_count = 0
    invoices = open_invoices(tx, business_id)
    for m in invoices:
        days = m.overdue_days(today)
        buckets[_bucket(days)] += m.balance
        total += m.balance
        c = customers.setdefault(m.customer_id, {
            "customer_id": m.customer_id, "name": m.customer_name if m.customer_id else None,
            "gstin": m.customer_gstin if m.customer_id else None, "open_invoices": 0, "owed": ZERO,
            "overdue": ZERO, "oldest_overdue_days": 0, "practice": False})
        c["open_invoices"] += 1
        c["owed"] += m.balance
        c["practice"] = c["practice"] or m.is_practice
        if days > 0:
            overdue += m.balance
            overdue_count += 1
            c["overdue"] += m.balance
            c["oldest_overdue_days"] = max(c["oldest_overdue_days"], days)
    if customers:  # the customer's name as it is now, falling back to the name on the newest invoice
        names = customer_names(tx, [k for k in customers if k is not None])
        for k, c in customers.items():
            if k in names:
                c["name"], c["gstin"] = names[k]
    rows = sorted(customers.values(), key=lambda c: (-c["oldest_overdue_days"], -c["owed"], c["name"] or "",
                                                       str(c["customer_id"])))
    if sort is not None:  # a stable sort: equal values keep the usual order, in both directions
        rows.sort(key=_OWED_SORTS[sort.lstrip("-")], reverse=sort.startswith("-"))
    page = rows[offset:] if limit is None else rows[offset:offset + limit]
    return {"today": today, "total": total, "overdue": overdue, "open_invoices": len(invoices),
            "overdue_invoices": overdue_count, "buckets": buckets,
            "customers": page, "customer_count": len(rows), "has_more": offset + len(page) < len(rows)}


def customer_invoices(tx, business_id: uuid.UUID, customer_id: uuid.UUID | None, today: date) -> list[InvoiceMoney]:
    """The open invoices of one customer, or of cash sales when `customer_id` is None (O-3)."""
    return [m for m in open_invoices(tx, business_id) if m.customer_id == customer_id]



def customer_name(tx, customer_id: uuid.UUID) -> tuple[str, str | None] | None:
    """(name, GSTIN) of one of this business's customers, or None for another business's or an unknown id."""
    return customer_names(tx, [customer_id]).get(customer_id)
