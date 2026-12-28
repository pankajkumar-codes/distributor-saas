"""Input tax credit for GSTR-3B Table 4(A)(5), from the period's GSTR-2B (#889, D-NUMBER).

The figure is what GSTR-2B makes available, with the seller's confirmed bills as the check, not the source. Where a
citation is the rule's own text it says so; where the choice is Kartaa's reading it says "judgement" (GST CA expert
answer of 28 December 2026):

- Credit only for invoices and debit notes in GSTR-2B: s.16(2)(aa); rule 36(4) (rule text). A confirmed bill in no
  current GSTR-2B is listed as "no credit until it is in your GSTR-2B", not counted.
- GSTR-2B lines marked ITC not available are left out: "Credit reflected in this table shall not be entered in Table 4(A)
  of FORM GSTR-3B" (GSTR-2B FAQ; rule text of the portal FAQ). The portal puts them in 4(D)(2).
- Reverse-charge lines are left out: their tax is paid in 3.1(d) and claimed in 4(A)(3) (rule text, 3B table titles).
- Lines rejected in IMS drop out of the recomputed GSTR-2B, so nothing here needs to remove them (IMS FAQ).
- Supplier credit notes are netted, and debit notes added: "4A(5) = (a) - (b) - (c)", "auto-populate on net basis"
  (GSTR-3B FAQ Q6, rule text of the portal FAQ). The figure can be below zero.
- A GSTR-2B invoice with no bill in Kartaa is still counted: s.16(2)(a) needs possession of the invoice, and the
  supplier's e-invoice or a downloaded copy serves (judgement). It is listed with "keep a copy of this invoice".
- A matched bill whose goods arrive after the period (Kartaa's `received_on`, #550) is left out this month: s.16(2)(b)
  (rule text); leaving it out of 4(A)(5), instead of reversing it in 4(B)(2), is a judgement until the circular is on
  file.
- Amended documents (b2ba, cdnra) are listed but not counted: how the portal nets an amendment against the original
  is not settled on file. The seller checks them against the GSTR-2B summary.
- Blocked credit under s.17(5) is not marked in GSTR-2B; the worksheet's note asks the seller to reverse it in 4(B)(1).

Pure over the records and bills (`compute`); `itc_from_2b` reads the bound business's current GSTR-2B files and bills.
Money is Decimal throughout.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from sqlalchemy import text

from app.modules.business.interface import add_months, fy_start
from app.modules.refdata import value_on
from platform_common.uow import UnitOfWork

from . import gstr2b

HEADS = ("igst", "cgst", "sgst", "cess")
AMENDMENTS = ("b2ba", "cdnra")
MAX_REFS = 20


def _zero() -> dict:
    return {h: Decimal() for h in HEADS}


@dataclass
class Group:
    """Documents of one kind, with their tax summed and the first numbers listed."""

    key: str
    count: int = 0
    taxes: dict = field(default_factory=_zero)
    refs: list = field(default_factory=list)

    def add(self, number: str, amounts: dict, sign: int = 1) -> None:
        self.count += 1
        for h in HEADS:
            self.taxes[h] += sign * amounts[h]
        if len(self.refs) < MAX_REFS:
            self.refs.append(number)


# The order the screen shows them. "matched", "no_bill", "credit", "debit" are counted; the rest are listed only.
COUNTED = ("matched", "no_bill", "debit", "credit")
LISTED = ("not_received", "not_in_2b", "not_available", "reverse_charge", "amendment")


@dataclass(frozen=True)
class ItcFrom2b:
    periods: tuple  # the GSTR-2B months used, "YYYY-MM"
    missing: tuple  # months of the return with no GSTR-2B uploaded; when any, the figure is not built
    total: dict  # head -> Decimal: what 4(A)(5) takes
    counted: tuple  # Group per key in COUNTED order, only keys with documents (credit taxes are positive, taken off)
    listed: tuple  # Group per key in LISTED order, only keys with documents


def _amounts(x) -> dict:
    return {h: getattr(x, h) for h in HEADS}


def compute(months: dict, received: dict, start: date, end: date) -> ItcFrom2b:
    """`months` maps "YYYY-MM" to that month's GSTR-2B match (`gstr2b.match`), or None when no GSTR-2B was uploaded;
    `received` maps a bill's review id to its `received_on`, where given."""
    groups = {k: Group(k) for k in (*COUNTED, *LISTED)}
    missing = tuple(p for p, m in months.items() if m is None)
    absent: dict = {}  # bills and notes in no current GSTR-2B, by id
    for m in months.values():
        if m is None:
            continue
        absent.update((b.id, b) for b in m.missing)
        for res in m.results:
            r = res.record
            name = f"{r.doc_number} ({r.supplier_name or r.supplier_gstin})"
            if r.section in AMENDMENTS:
                groups["amendment"].add(name, _amounts(r))
            elif r.reverse_charge:
                groups["reverse_charge"].add(name, _amounts(r))
            elif not r.itc_available:
                groups["not_available"].add(name, _amounts(r))
            elif r.doc_type == "credit":
                groups["credit"].add(name, _amounts(r))
            elif res.bill is not None and (got := received.get(res.bill.review_id)) is not None and got > end:
                groups["not_received"].add(name, _amounts(r))
            elif r.doc_type == "debit":
                groups["debit"].add(name, _amounts(r))
            elif res.bill is None or res.status == "possible":
                groups["no_bill"].add(name, _amounts(r))
            else:
                groups["matched"].add(name, _amounts(r))
    for b in absent.values():  # a bill counts in the month its goods arrived (#550), else its bill date
        if b.kind == "bill" and start <= (received.get(b.review_id) or b.doc_date) <= end:
            groups["not_in_2b"].add(f"{b.number} ({b.supplier_name or b.supplier_gstin})", _amounts(b))
    total = _zero()
    if not missing:
        for k in ("matched", "no_bill", "debit"):
            for h in HEADS:
                total[h] += groups[k].taxes[h]
        for h in HEADS:
            total[h] -= groups["credit"].taxes[h]
    return ItcFrom2b(tuple(p for p, m in months.items() if m is not None), missing, total,
                     tuple(groups[k] for k in COUNTED if groups[k].count),
                     tuple(groups[k] for k in LISTED if groups[k].count))


def _months(start: date, end: date) -> list[str]:
    out, d = [], date(start.year, start.month, 1)
    while d <= end:
        out.append(f"{d.year:04d}-{d.month:02d}")
        d = add_months(d, 1)
    return out


def itc_from_2b(uow: UnitOfWork, start: date, end: date, today: date) -> ItcFrom2b | None:
    """The bound business's 4(A)(5) from its current GSTR-2B for each month of the period, or None when it has
    uploaded no GSTR-2B for any of them (the worksheet then shows the bill total, as before)."""
    current = gstr2b._current_files(uow)
    wanted = _months(start, end)
    if not any(p in current for p in wanted):
        return None
    bills = gstr2b._bills(uow)
    tolerance = Decimal(str(value_on(uow.tx, "purchases.gstr2b.match_tolerance", today)))
    months: dict = {}
    for p in wanted:
        if p not in current:
            months[p] = None
            continue
        pend = gstr2b.period_end(p)
        others = [i for q, i in current.items() if q != p]
        records = gstr2b._records(uow, current[p])
        months[p] = gstr2b.match(records, bills, tolerance, period_end=pend, seen=gstr2b._seen(uow, others),
                                 earliest=fy_start(add_months(fy_start(pend), -1)))
    ids = list({b.review_id for b in bills if b.review_id is not None})  # a note may have no bill (#890)
    received = dict(uow.tx.execute(text(
        "select id, received_on from imports.purchase_reviews where business_id = :b and id = any(:i)"
        " and received_on is not null"), {"b": uow.principal.business_id, "i": ids}).all()) if ids else {}
    return compute(months, received, start, end)
