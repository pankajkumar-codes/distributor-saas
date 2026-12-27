"""Credit and debit notes (#456; CGST s.34, Rule 53(1A); LLD-4 §5), made from an issued invoice in one request.

The invoice is never changed. A note credits part or all of what is left on each of its lines:

- by quantity, for goods returned: the credited taxable value is the line's taxable value for that share of its
  quantity, and the goods come back to stock or are recorded as returned and written off (rule 56(2));
- by amount, for a value or tax charged too high, or goods deficient: no stock moves.

Each tax component is credited in proportion to the taxable value. The note that credits the last of a line takes
exactly what is left of its taxable value and of each tax, so the notes on a line can never add up to more than the
line, and rounding never leaves a paisa behind. The remaining amounts are read and the note written under a
transaction-scoped advisory lock on the invoice, so two notes made at once can't both credit the same remainder.

A practice invoice gets a practice note (PR-CN-0001, Pankaj's choice on #456), never in GST filing. A live note follows the
live numbering (CN/YY-MM/NNNNNN, D-114) and is assigned to the return covering its date, or rolled forward when that
is filed (the filing interface target_return_instance, refdata credit_note_locked_treatment). The law's last date (s.34(2)) is checked on the note date.

A debit note (s.34(3): the invoice charged too little) adds to an invoice line, by amount (taxable value charged too
low) or by quantity (more goods sent than invoiced, at the line's own value per unit; the extra goods leave stock). Its
tax is the line's rate on the added value, each component rounded on its own as the invoice does. It has no last
date, its own series (DN/YY-MM/NNNNNN live, PR-DN- practice) and, live, goes in the return covering its date like a
credit note (GSTR-1 FAQ 17). What is left to credit on a line is the invoice line plus its debit notes less its credit
notes.

A note follows its invoice's round-off (D-174), whatever the setting is on the note's day: on an invoice whose total was
rounded, a note's total is rounded to the nearest rupee too, and the credit note that credits the last of it takes what
is left of the printed total, so a fully credited invoice always ends at zero. The taxable value and tax stay exact.

A finalized document needs a draft (its draft_id is required): the note writes one as its input record and marks it
finalized in the same unit of work, exactly as finalize does.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import bindparam, text
from sqlalchemy.types import JSON

from app.modules.business.interface import (
    SeriesSetting,
    default_series_setting,
    fy_of,
    logo_for_print,
    series_setting,
    signature_for_print,
    stock_since,
)
from app.modules.catalog.interface import record_credit_note_return, record_debit_note_out
from app.modules.filing.interface import DocumentRef, target_return_instance
from app.modules.refdata import value_on
from platform_common import audit
from platform_common.errors import Deny, Invalid
from platform_common.ids import uuid7
from platform_common.money import AMOUNT_LIMIT, round_to_paise
from platform_common.uow import UnitOfWork

from . import finalize, invoicing
from .drafts import MAX_LINES
from .compute import words
from .compute.core import to_rupee

# The s.34(1) grounds (GST CA expert, 2026-11-26), plus a discount given after the sale (#720): Finance Act 2026
# ss.153-154 (s.15(3)(b) rewritten, the discount added to s.34(1)), in force 1 Nov 2026 by Notification 03/2026-CT.
# It is offered only on an invoice dated when refdata `credit_note.discount_reason.enabled` is true (JUDGEMENT, CA
# notifications review v1 note A: the new rule applies to supplies made from that date).
REASONS = {
    "goods_returned": "Goods returned",
    "value_too_high": "Taxable value or tax charged too high",
    "deficient": "Goods or services deficient",
    "discount": "Discount given after the sale",
}
DISCOUNT = "discount"
# s.34(3): a debit note when the taxable value or tax charged is less than payable. A tax-only debit note (a wrong
# rate) is not offered: the line's rate is fixed on the invoice.
DEBIT_REASONS = {
    "value_too_low": "Taxable value charged too low",
    "more_goods": "More goods sent than invoiced",
}
KIND_LABEL = {"credit_note": "credit note", "debit_note": "debit note"}
STOCK_TREATMENTS = ("restock", "write_off")
_QTY = re.compile(r"^[0-9]{1,15}(\.[0-9]{1,3})?$")
_MONEY = re.compile(r"^[0-9]{1,16}(\.[0-9]{1,2})?$")
_ZERO = Decimal()
TOO_LARGE = "This amount is too large. Check the quantity or amount."  # #481: past what a money column holds
METHOD = {"credit_note": "credit-note-1", "debit_note": "debit-note-1"}


@dataclass(frozen=True)
class LineState:
    line_id: uuid.UUID
    line_no: int
    product_id: uuid.UUID | None
    code: str | None
    name: str
    hsn: str
    uqc: str
    rate: Decimal
    rate_confirmed: bool
    quantity: Decimal | None
    taxable: Decimal
    taxes: dict[str, Decimal]  # component -> amount on the invoice line
    tax_rates: dict[str, Decimal]  # component -> its rate on the invoice line
    # Net of the notes so far: credit notes less debit notes, so a debit note makes more room to credit.
    credited_quantity: Decimal
    credited_taxable: Decimal
    credited_taxes: dict[str, Decimal]

    @property
    def remaining_quantity(self) -> Decimal | None:
        return None if self.quantity is None else self.quantity - self.credited_quantity

    @property
    def remaining_taxable(self) -> Decimal:
        return self.taxable - self.credited_taxable

    def remaining_tax(self, component: str) -> Decimal:
        return self.taxes[component] - self.credited_taxes.get(component, _ZERO)


@dataclass(frozen=True)
class CreditState:
    invoice: dict
    lines: tuple[LineState, ...]
    notes: tuple[dict, ...]  # credit and debit notes already made against the invoice, oldest first
    last_date: date  # s.34(2): the latest note date the law allows (the annual-return limb is not checked)
    discount_allowed: bool = False  # #720: the invoice is dated when a discount credit note is allowed
    buyer_registered: bool = False  # the invoice names a buyer GSTIN: which s.34(2) proviso limb the screen shows

    @property
    def reasons(self) -> dict[str, str]:
        """The credit-note reasons this invoice takes: the discount only when the law allows it for its date."""
        return {k: v for k, v in REASONS.items() if k != DISCOUNT or self.discount_allowed}

    @property
    def remaining_total(self) -> Decimal:
        """The printed totals: the invoice's plus its debit notes' less its credit notes'. Without round-off this is
        exactly what is left of the lines and their taxes."""
        return self.invoice["doc_total"] + sum(
            (n["doc_total"] if n["kind"] == "debit_note" else -n["doc_total"] for n in self.notes), _ZERO)


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


def last_date(uow: UnitOfWork, invoice_date: date) -> date:
    """s.34(2): 30 November after the end of the invoice's FY (refdata credit_note.deadline_month_day)."""
    month, day = (int(x) for x in str(value_on(uow.tx, "credit_note.deadline_month_day", invoice_date)).split("-"))
    fy_start, _ = fy_of(invoice_date).split("-")
    fy_end_year = int(fy_start) + 1
    return date(fy_end_year, month, day)


def credit_state(uow: UnitOfWork, invoice_id: uuid.UUID) -> CreditState:
    """What is left to credit on an issued invoice of this business; anything else is a 404."""
    doc = finalize.get_document(uow, invoice_id)
    if doc["kind"] != "invoice":
        raise Deny("not_found")
    b = _business(uow)
    lines = uow.tx.execute(
        text("select id, line_no, product_id, code, name, hsn, uqc, rate, rate_confirmed, quantity, taxable"
             " from sales.document_lines where document_id = :d and business_id = :b order by line_no"),
        {"d": invoice_id, "b": b},
    ).mappings().all()
    taxes: dict[uuid.UUID, dict[str, Decimal]] = {}
    rates: dict[uuid.UUID, dict[str, Decimal]] = {}
    for r in uow.tx.execute(
        text("select t.line_id, t.component, t.amount, t.rate from sales.document_line_taxes t"
             " join sales.document_lines l on l.id = t.line_id and l.business_id = t.business_id"
             " where l.document_id = :d and t.business_id = :b"),
        {"d": invoice_id, "b": b},
    ):
        taxes.setdefault(r.line_id, {})[r.component] = r.amount
        rates.setdefault(r.line_id, {})[r.component] = r.rate
    credited_q: dict[uuid.UUID, Decimal] = {}
    credited_t: dict[uuid.UUID, Decimal] = {}
    credited_tax: dict[uuid.UUID, dict[str, Decimal]] = {}
    for r in uow.tx.execute(
        text("select l.original_line_id, coalesce(sum(case n.kind when 'credit_note' then l.quantity else -l.quantity end),"
             " 0) as credited_qty, sum(case n.kind when 'credit_note' then l.taxable else -l.taxable end)"
             " as credited_taxable"
             " from sales.document_lines l join sales.documents n on n.id = l.document_id and n.business_id = l.business_id"
             " where n.business_id = :b and n.kind in ('credit_note', 'debit_note') and n.original_document_id = :d"
             " group by l.original_line_id"),
        {"d": invoice_id, "b": b},
    ):
        credited_q[r.original_line_id], credited_t[r.original_line_id] = r.credited_qty, r.credited_taxable
    for r in uow.tx.execute(
        text("select l.original_line_id, t.component,"
             " sum(case n.kind when 'credit_note' then t.amount else -t.amount end) as a from sales.document_line_taxes t"
             " join sales.document_lines l on l.id = t.line_id and l.business_id = t.business_id"
             " join sales.documents n on n.id = l.document_id and n.business_id = l.business_id"
             " where n.business_id = :b and n.kind in ('credit_note', 'debit_note') and n.original_document_id = :d"
             " group by l.original_line_id, t.component"),
        {"d": invoice_id, "b": b},
    ):
        credited_tax.setdefault(r.original_line_id, {})[r.component] = r.a
    notes = uow.tx.execute(
        text("select id, kind, doc_number, doc_date, reason_code, doc_total, is_practice from sales.documents"
             " where business_id = :b and kind in ('credit_note', 'debit_note') and original_document_id = :d"
             " order by finalized_at, id"),
        {"d": invoice_id, "b": b},
    ).mappings().all()
    states = tuple(
        LineState(
            line_id=ln["id"], line_no=ln["line_no"], product_id=ln["product_id"], code=ln["code"], name=ln["name"],
            hsn=ln["hsn"], uqc=ln["uqc"], rate=ln["rate"], rate_confirmed=ln["rate_confirmed"],
            quantity=ln["quantity"], taxable=ln["taxable"], taxes=taxes.get(ln["id"], {}),
            tax_rates=rates.get(ln["id"], {}), credited_quantity=credited_q.get(ln["id"], _ZERO),
            credited_taxable=credited_t.get(ln["id"], _ZERO), credited_taxes=credited_tax.get(ln["id"], {}),
        )
        for ln in lines
    )
    registered = uow.tx.execute(
        text("select counterparty_gstin is not null from sales.documents where id = :d and business_id = :b"),
        {"d": invoice_id, "b": b},
    ).scalar_one()
    return CreditState(doc, states, tuple(dict(n) for n in notes), last_date(uow, doc["doc_date"]),
                       discount_allowed(uow, doc["doc_date"]), registered)


def discount_allowed(uow: UnitOfWork, invoice_date: date) -> bool:
    """#720: a credit note for a discount given after the sale, for an invoice of this date (refdata
    credit_note.discount_reason.enabled, read on the invoice date: true from 1 Nov 2026)."""
    return bool(value_on(uow.tx, "credit_note.discount_reason.enabled", invoice_date))


def _quantity(raw, field: str) -> Decimal:
    if not isinstance(raw, str) or not _QTY.match(raw.strip()) or Decimal(raw.strip()) <= 0:
        raise Invalid("quantity_invalid", "Enter a quantity above 0 with up to 3 decimals", field=field)
    return Decimal(raw.strip())


def _amount(raw, field: str) -> Decimal:
    if not isinstance(raw, str) or not _MONEY.match(raw.strip()) or Decimal(raw.strip()) <= 0:
        raise Invalid("amount_invalid", "Enter an amount above 0 with up to 2 decimals, like 120.50", field=field)
    return Decimal(raw.strip())


@dataclass(frozen=True)
class NoteLine:
    original: LineState
    quantity: Decimal | None
    taxable: Decimal
    taxes: dict[str, Decimal]


def plan(state: CreditState, body: dict, rounding: str) -> list[NoteLine]:
    """The note's lines from the request, or Invalid naming the first field at fault. Pure: reads only `state`."""
    reason = body.get("reason")
    by_quantity = reason == "goods_returned"
    sent = body.get("lines") or []
    if not sent:
        raise Invalid("lines_required", "Choose at least one line to credit", field="lines")
    if len(sent) > MAX_LINES:
        raise Invalid("too_many_lines", f"A credit note can have at most {MAX_LINES} lines", field="lines")
    by_id = {str(ln.line_id): ln for ln in state.lines}
    seen: set[str] = set()
    out = []
    for i, ln in enumerate(sent):
        field = f"lines.{i}"
        key = str(ln.get("original_line_id") or "")
        orig = by_id.get(key)
        if orig is None:
            raise Invalid("line_not_on_invoice", "Choose a line of this invoice", field=f"{field}.original_line_id")
        if key in seen:
            raise Invalid("line_repeated", "Each invoice line can appear once in a note", field=f"{field}.original_line_id")
        seen.add(key)
        if orig.remaining_taxable <= 0:
            raise Invalid("line_fully_credited", "This line has been credited in full already", field=field)
        if by_quantity:
            if ln.get("taxable") is not None:
                raise Invalid("quantity_or_amount", "Goods returned are credited by quantity", field=f"{field}.taxable")
            if orig.quantity is None or orig.quantity <= 0:
                raise Invalid("no_quantity", "This line has no quantity; credit it by amount", field=f"{field}.quantity")
            q = _quantity(ln.get("quantity"), f"{field}.quantity")
            if q > orig.remaining_quantity:
                raise Invalid("credit_quantity_too_high", f"At most {orig.remaining_quantity.normalize():f} can be"
                              " credited on this line", field=f"{field}.quantity")
            closing = q == orig.remaining_quantity
            taxable = orig.remaining_taxable if closing else min(
                orig.remaining_taxable, round_to_paise(orig.taxable * q / orig.quantity, rounding=rounding))
        else:
            if ln.get("quantity") is not None:
                raise Invalid("quantity_or_amount", "A price or deficiency credit is an amount, not a quantity",
                              field=f"{field}.quantity")
            q = None
            taxable = _amount(ln.get("taxable"), f"{field}.taxable")
            if taxable > orig.remaining_taxable:
                raise Invalid("credit_value_too_high", f"At most {orig.remaining_taxable:f} can be credited on this"
                              " line", field=f"{field}.taxable")
            closing = taxable == orig.remaining_taxable
        taxes = {
            c: orig.remaining_tax(c) if closing else min(
                orig.remaining_tax(c), round_to_paise(amount * taxable / orig.taxable, rounding=rounding))
            for c, amount in orig.taxes.items()
        }
        out.append(NoteLine(orig, q, taxable, taxes))
    _within_limit(out)
    return out


def _within_limit(lines: list[NoteLine]) -> None:
    """A note's total must fit a money column (#481). A credit note can reach it only by crediting what large debit
    notes added; a debit note has no other cap."""
    if sum((ln.taxable + sum(ln.taxes.values(), _ZERO) for ln in lines), _ZERO) >= AMOUNT_LIMIT:
        raise Invalid("amount_too_large", TOO_LARGE, field="lines")


def plan_debit(state: CreditState, body: dict, rounding: str) -> list[NoteLine]:
    """A debit note's lines from the request, or Invalid naming the first field at fault. Pure: reads only `state`.
    Nothing caps a debit note but what an amount can hold (#481); its tax is the line's own rate on the added value."""
    more_goods = body.get("reason") == "more_goods"
    sent = body.get("lines") or []
    if not sent:
        raise Invalid("lines_required", "Choose at least one line to add to", field="lines")
    if len(sent) > MAX_LINES:
        raise Invalid("too_many_lines", f"A debit note can have at most {MAX_LINES} lines", field="lines")
    by_id = {str(ln.line_id): ln for ln in state.lines}
    seen: set[str] = set()
    out = []
    for i, ln in enumerate(sent):
        field = f"lines.{i}"
        key = str(ln.get("original_line_id") or "")
        orig = by_id.get(key)
        if orig is None:
            raise Invalid("line_not_on_invoice", "Choose a line of this invoice", field=f"{field}.original_line_id")
        if key in seen:
            raise Invalid("line_repeated", "Each invoice line can appear once in a note", field=f"{field}.original_line_id")
        seen.add(key)
        if orig.taxable <= 0:
            raise Invalid("line_has_no_value", "This line has no taxable value to add to", field=field)
        if more_goods:
            if ln.get("taxable") is not None:
                raise Invalid("quantity_or_amount", "More goods sent are added by quantity", field=f"{field}.taxable")
            if orig.quantity is None or orig.quantity <= 0:
                raise Invalid("no_quantity", "This line has no quantity; add to it by amount", field=f"{field}.quantity")
            q = _quantity(ln.get("quantity"), f"{field}.quantity")
            exact = orig.taxable * q / orig.quantity
            if exact >= AMOUNT_LIMIT:  # before rounding, which can't take a number this long
                raise Invalid("amount_too_large", TOO_LARGE, field=f"{field}.quantity")
            taxable = round_to_paise(exact, rounding=rounding)
            if taxable <= 0:
                raise Invalid("quantity_invalid", "This quantity is worth less than a paisa", field=f"{field}.quantity")
        else:
            if ln.get("quantity") is not None:
                raise Invalid("quantity_or_amount", "A value charged too low is an amount, not a quantity",
                              field=f"{field}.quantity")
            q = None
            taxable = _amount(ln.get("taxable"), f"{field}.taxable")
        taxes = {c: round_to_paise(taxable * orig.tax_rates[c] / 100, rounding=rounding) for c in orig.taxes}
        out.append(NoteLine(orig, q, taxable, taxes))
    _within_limit(out)
    return out


def note_total(state: CreditState, lines: list[NoteLine], exact: Decimal, *, debit: bool, rounding: str) -> Decimal:
    """The printed total of a note on an invoice whose total was rounded (D-174). Pure."""
    rounded = to_rupee(exact, rounding)
    if debit:
        return rounded
    credited = {ln.original.line_id: ln.taxable for ln in lines}
    if all(ln.remaining_taxable == credited.get(ln.line_id, _ZERO) for ln in state.lines):
        return state.remaining_total  # the last of it: whatever earlier rounding left
    return min(rounded, state.remaining_total)


def _supply_class(invoice: dict) -> str:
    """CDNR to a registered buyer; CDNUR for a large inter-state sale to a consumer (B2CL); otherwise the note is netted
    in B2CS (LLD-4 §5, GST CA expert v2 §3). The same for a credit and a debit note."""
    if invoice["counterparty_gstin"]:
        return "CDNR"
    return "CDNUR" if invoice["supply_class"] == "B2CL" else "B2CS"


def create(uow: UnitOfWork, invoice_id: uuid.UUID, body: dict, today: date, kind: str = "credit_note") -> dict:
    """Issues a credit or debit note against `invoice_id` and returns it (as finalize.get_document does)."""
    debit = kind == "debit_note"
    label = KIND_LABEL[kind]
    reasons = DEBIT_REASONS if debit else REASONS
    tx, b = uow.tx, _business(uow)
    finalize.get_document(uow, invoice_id)  # a 404 before taking the lock, for another business's id
    invoicing.require(uow)
    tx.execute(text("select pg_advisory_xact_lock(hashtextextended('cn:' || :d, 0))"), {"d": str(invoice_id)})
    if tx.execute(text("select 1 from sales.document_cancellations where document_id = :d and business_id = :b"),
                  {"d": invoice_id, "b": b}).first() is not None:
        raise Invalid("invoice_cancelled", f"This invoice is cancelled, so it can't have a {label}", field="invoice")
    state = credit_state(uow, invoice_id)
    inv = tx.execute(
        text("select id, doc_number, doc_date, is_practice, gstin, customer_id, counterparty_gstin, counterparty_name,"
             " pos_state_code, is_inter_state, supply_class, utgst, rounding_mode, print, supplier_state_code, round_off"
             " from sales.documents where id = :d and business_id = :b"),
        {"d": invoice_id, "b": b},
    ).mappings().one()
    reason = body.get("reason")
    if reason not in reasons:
        raise Invalid("reason_invalid", f"Choose why you are making this {label}", field="reason")
    if not debit and reason == DISCOUNT and not state.discount_allowed:
        raise Invalid("discount_not_in_force", "A credit note for a discount given after the sale is allowed only on"
                      " invoices dated from 1 November 2026 (Finance Act 2026). For invoices before 1 Nov 2026, a"
                      " discount credit note lowers tax only if the discount was agreed at or before the sale and linked"
                      " to the invoice (section 15(3)(b) as it stood then); use the reason that fits, or none.",
                      field="reason")
    stock = body.get("stock_treatment")
    if reason == "goods_returned":
        # While the business doesn't track stock (#800) the choice can be left out: nothing goes back to stock anyway.
        if stock not in STOCK_TREATMENTS and not (stock is None and stock_since(uow.tx) is None):
            raise Invalid("stock_treatment_required", "Say whether the returned goods go back to stock or are written"
                          " off", field="stock_treatment")
    elif stock is not None:
        raise Invalid("stock_treatment_not_allowed", "Only returned goods take this choice", field="stock_treatment")
    note_date = body.get("doc_date") or today
    if isinstance(note_date, str):
        try:
            note_date = date.fromisoformat(note_date)
        except ValueError:
            raise Invalid("date_invalid", "Enter the note date as YYYY-MM-DD", field="doc_date") from None
    if note_date > today:
        raise Invalid("date_in_future", f"A {label} can't be dated after today", field="doc_date")
    if note_date < inv["doc_date"]:
        raise Invalid("date_before_invoice", f"A {label} can't be dated before its invoice", field="doc_date")
    if not debit and note_date > state.last_date:
        raise Invalid("credit_note_too_late", f"The last date for a credit note on this invoice was"
                      f" {state.last_date:%d-%m-%Y} (30 November after the financial year ends)", field="doc_date")
    lines = (plan_debit if debit else plan)(state, body, inv["rounding_mode"])
    practice = inv["is_practice"]
    supply_class = _supply_class(inv)
    assigned = None
    setting: SeriesSetting | None = None
    if not practice:
        if not finalize.live_enabled(uow, today):
            raise Invalid("live_numbering_unavailable", f"Live {label}s aren't available yet.", field="numbering")
        setting = series_setting(tx, kind) or default_series_setting(kind)
        assigned = target_return_instance(
            tx, inv["gstin"], kind, note_date, supply_class,
            DocumentRef(inv["id"], inv["doc_number"], inv["doc_date"]), today=today)
    fy = fy_of(note_date)
    series_id, number = finalize.allocate(uow, gstin=inv["gstin"], kind=kind, fy=fy, practice=practice,
                                          setting=setting, on=note_date)
    taxable_total = sum((ln.taxable for ln in lines), _ZERO)

    def tax(component: str) -> Decimal:
        return sum((ln.taxes.get(component, _ZERO) for ln in lines), _ZERO)

    cgst, sgst, igst = tax("CGST"), tax("SGST") + tax("UTGST"), tax("IGST")
    exact = total = taxable_total + cgst + sgst + igst
    if (inv["print"] or {}).get("round_off") or inv["round_off"]:  # a rounded invoice from before D-174 has no mark
        total = note_total(state, lines, exact, debit=debit, rounding=inv["rounding_mode"])
    print_ = {**(inv["print"] or {}), "original": {"number": inv["doc_number"], "date": inv["doc_date"].isoformat()},
              "reason": reasons[reason], "stock_treatment": stock}
    # #601: a note carries the signature current when it is issued, not the one its invoice printed.
    print_.pop("signature_id", None)
    signature_id = signature_for_print(tx, today)
    if signature_id is not None:
        print_["signature_id"] = signature_id
    # #613: the same for the logo.
    print_.pop("logo_id", None)
    logo_id = logo_for_print(tx, today)
    if logo_id is not None:
        print_["logo_id"] = logo_id
    bill_to = print_.get("bill_to")
    draft_id, document_id, me = uuid7(), uuid7(), uow.principal.user_id
    tx.execute(
        text("insert into sales.drafts (id, business_id, kind, customer_id, bill_to, ship_to, doc_date,"
             " original_document_id, reason_code, stock_treatment, created_by, updated_by) values (:id, :b,"
             " :kind, :customer, :bill_to, :ship_to, :doc_date, :orig, :reason, :stock, :me, :me)"
             ).bindparams(bindparam("bill_to", type_=JSON(none_as_null=True)),
                          bindparam("ship_to", type_=JSON(none_as_null=True))),
        {"id": draft_id, "b": b, "kind": kind, "customer": inv["customer_id"], "bill_to": bill_to, "ship_to": print_.get("ship_to"),
         "doc_date": note_date, "orig": invoice_id, "reason": reason, "stock": stock, "me": me},
    )
    for n, ln in enumerate(lines, start=1):
        tx.execute(
            text("insert into sales.draft_lines (id, business_id, draft_id, line_no, original_line_id, quantity,"
                 " credit_taxable, debit_taxable) values (:id, :b, :d, :n, :orig, :q, :ct, :dt)"),
            {"id": uuid7(), "b": b, "d": draft_id, "n": n, "orig": ln.original.line_id, "q": ln.quantity,
             "ct": None if ln.quantity is not None or debit else ln.taxable,
             "dt": None if ln.quantity is not None or not debit else ln.taxable},
        )
    tx.execute(
        text(
            "insert into sales.documents (id, business_id, draft_id, kind, is_practice, series_id, doc_number, doc_date,"
            " fy, gstin, supplier_state_code, customer_id, counterparty_gstin, counterparty_name, pos_state_code,"
            " is_inter_state, supply_class, return_instance_id, return_period, credit_days, due_date,"
            " original_document_id, reason_code, stock_treatment, gross_total, line_discount_total, invoice_discount,"
            " charges_total, taxable_total, cgst_total, sgst_total, utgst, igst_total, round_off, doc_total,"
            " amount_in_words, print, rounding_mode, method_version, finalized_by) values (:id, :b, :draft,"
            " :kind, :practice, :series, :number, :doc_date, :fy, :gstin, :supplier_state, :customer, :cp_gstin,"
            " :cp_name, :pos, :inter, :class, :instance, :period, 0, null, :orig, :reason, :stock, :taxable, 0, 0, 0,"
            " :taxable, :cgst, :sgst, :utgst, :igst, :round_off, :total, :words, :print, :rounding, :method, :me)"
        ).bindparams(bindparam("print", type_=JSON)),
        {"id": document_id, "b": b, "draft": draft_id, "kind": kind, "practice": practice, "series": series_id, "number": number,
         "doc_date": note_date, "fy": fy, "gstin": inv["gstin"], "supplier_state": inv["supplier_state_code"],
         "customer": inv["customer_id"], "cp_gstin": inv["counterparty_gstin"], "cp_name": inv["counterparty_name"],
         "pos": inv["pos_state_code"], "inter": inv["is_inter_state"], "class": supply_class,
         "instance": None if assigned is None else assigned.id,
         "period": None if assigned is None else assigned.period, "orig": invoice_id, "reason": reason, "stock": stock,
         "taxable": taxable_total, "cgst": cgst, "sgst": sgst, "utgst": inv["utgst"], "igst": igst, "total": total,
         "round_off": total - exact,
         "words": words.inr(total), "print": print_, "rounding": inv["rounding_mode"], "method": METHOD[kind], "me": me},
    )
    for n, ln in enumerate(lines, start=1):
        line_id = uuid7()
        o = ln.original
        tx.execute(
            text("insert into sales.document_lines (id, business_id, document_id, line_no, product_id, original_line_id,"
                 " code, name, hsn, uqc, quantity, unit_price, gross, line_discount, discount_share, charge_share,"
                 " taxable, rate, rate_confirmed) values (:id, :b, :doc, :n, :product, :orig, :code, :name, :hsn, :uqc,"
                 " :q, null, :taxable, 0, 0, 0, :taxable, :rate, :confirmed)"),
            {"id": line_id, "b": b, "doc": document_id, "n": n, "product": o.product_id, "orig": o.line_id,
             "code": o.code, "name": o.name, "hsn": o.hsn, "uqc": o.uqc, "q": ln.quantity, "taxable": ln.taxable,
             "rate": o.rate, "confirmed": o.rate_confirmed},
        )
        for component, amount in ln.taxes.items():
            tx.execute(
                text("insert into sales.document_line_taxes (line_id, business_id, component, rate, amount)"
                     " values (:line, :b, :component, :rate, :amount)"),
                {"line": line_id, "b": b, "component": component, "rate": o.tax_rates[component], "amount": amount},
            )
        if reason == "goods_returned" and o.product_id is not None:
            record_credit_note_return(uow, product_id=o.product_id, quantity=ln.quantity, note_id=document_id,
                                      note_line_id=line_id, on=note_date, practice=practice,
                                      write_off=stock == "write_off")
        if reason == "more_goods" and o.product_id is not None:
            record_debit_note_out(uow, product_id=o.product_id, quantity=ln.quantity, note_id=document_id,
                                  note_line_id=line_id, on=note_date, practice=practice)
    tx.execute(text("update sales.drafts set status = 'finalized' where id = :d and business_id = :b"),
               {"d": draft_id, "b": b})
    audit.record(
        uow, f"{kind}.issued", "document", document_id,
        data={"number": number, "practice": practice, "original_id": str(invoice_id),
              "original_number": inv["doc_number"], "reason": reason}
        | ({} if assigned is None else {"return_period": assigned.period, "form": assigned.form}),
    )
    return finalize.get_document(uow, document_id)
