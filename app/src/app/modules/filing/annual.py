"""Annual return (GSTR-9) preparation (#706, docs/ANNUAL_RETURN.md).

Off until refdata `filing.gstr9.enabled` is true: every route checks `require_enabled` first and answers 404 while it is off.

Three things per GSTIN and financial year:

- which of the year's GSTR-1, IFF and GSTR-3B are marked filed in Kartaa (`months`);
- a worksheet of the GSTR-9 figures Kartaa can add up from those filed returns (`build`): a GSTR-1 or IFF counts as its
  lock snapshot, what was filed; a GSTR-3B counts as the worksheet version and the entries it had when it was marked
  filed. A return that is not filed, or a month with no return here, is listed and left out, never estimated;
- what the business said about the year (`state`): its turnover answer and the outcome, filed or not required. These are
  insert-only rows; an outcome is undone only by a `reopened` row with a reason, and the history stays (CLAUDE.md rule 9).

The portal pre-fills most of GSTR-9 from the filed returns, and locks Tables 6A, 8A and 9 (GSTR-9 FAQ Q19 to Q21), so the
worksheet is a check beside the portal's figures, not the source of the return. Table 17 is the exception: the taxpayer
types it and the portal will not compute without it.

The labels follow the form as changed from FY 2024-25 by Notification 13/2025-Central Tax (GST CA expert,
team/program-lead/ca-notifications-2025-26-review-v1.md, issue #719): 6A is split into 6A1 and 6A2 on the portal and the
worksheet's 6A stays the total to compare; Table 7 is entered row by row; Tables 12 and 13 must be filled. No table is
called optional: the base wording of the optional-table notes is not on file (OQ-AR-3).

The table mapping is PROVISIONAL (CLAUDE.md rule 12). The GST CA expert agreed it
(team/program-lead/ca-gstr9-mapping-answer-v1.md, issue #706) but the GSTR-9 form text is not on file, so `MAPPING_STATUS` stays
"provisional" until the form text is on file (the Form GSTR-9 instructions); the screen and the Excel say to check each
figure against the portal's auto-filled value (GSTR-9 FAQ Q18-Q21, #858). Money is Decimal, added without re-rounding.
"""

import uuid
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.business.interface import fy_of, fy_quarters, gstin_state, is_fy, previous_fy, quarter_months
from app.modules.refdata import RefdataMissing, first_valid_from, provenance_on, value_on
from platform_common import audit
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.uow import UnitOfWork

from . import periods, snapshots, worksheet
from .gstr1 import Amounts
from .lock import ARN_MAX
from .periods import ReturnInstance

SWITCH = "filing.gstr9.enabled"
MAPPING_STATUS = "provisional"  # see the module note; a confirmation changes this, a correction changes BUILDER_VERSION too
BUILDER_VERSION = "ar-2"  # ar-2: wording follows the form from FY 2024-25 (issue #719); no figure changed
REASON_MAX = 500
HEADS = ("taxable_value", "igst", "cgst", "sgst", "cess")
TAX_HEADS = HEADS[1:]

# (code, what the seller reads, whether the table has a taxable value column, where the figure comes from)
LINES: tuple[tuple[str, str, bool, str], ...] = (
    ("4A", "Sales to consumers (B2C), after their credit and debit notes", True, "GSTR1"),
    ("4B", "Sales to registered buyers (B2B)", True, "GSTR1"),
    ("4I", "Credit notes to registered buyers", True, "GSTR1"),
    ("4J", "Debit notes to registered buyers", True, "GSTR1"),
    ("6A", "Input tax credit taken in GSTR-3B (total; the portal shows it as 6A1 and 6A2)", False, "GSTR3B"),
    ("7", "Input tax credit reversed (total; on the portal you enter it row by row)", False, "GSTR3B"),
    ("9", "Tax payable", False, "GSTR3B"),
)
# What Kartaa does not hold, in the order of the form. Shown as "fill these on the portal".
NOT_BUILT: tuple[tuple[str, str], ...] = (
    ("4C to 4G", "Exports, SEZ supplies, advances and purchases under reverse charge."),
    ("4K, 4L", "Amendments to earlier supplies."),
    ("5", "Exempt, nil-rated and non-GST supplies."),
    ("6B to 6M", "Input tax credit split into inputs, capital goods and input services, imports and reverse charge."),
    ("7A to 7H", "Input tax credit reversed, row by row, with rows 7A1 (rule 37A) and 7A2 (rule 38). One total is not accepted."),
    ("8", "Input tax credit as per GSTR-2B, with row 8H1. The portal fills 8A."),
    ("9 paid", "Tax paid in cash and through input tax credit, interest, late fee, penalty and other amounts. The portal fills these "
     "and shows the difference."),
    ("10, 11", "Sales of this year, or tax added or reduced, that you reported in next year's April to October returns filed by "
     "30 November."),
    ("12, 13", "Input tax credit of this year that you reversed (12) or took (13) in next year's April to October returns filed by "
     "30 November. Both must be filled."),
    ("14 to 16", "Tax paid on those corrections, refunds, demands and other details."),
    ("18", "HSN summary of purchases."),
)

Status = Literal["filed", "not_filed", "not_in_kartaa", "upcoming"]


def enabled(tx: Session, today: date) -> bool:
    return value_on(tx, SWITCH, today) is True


def require_enabled(uow: UnitOfWork, today: date) -> None:
    if not enabled(uow.tx, today):
        raise Deny("not_found")


# ---- the year --------------------------------------------------------------------------------------------------------


def year_of(fy: str) -> tuple[date, date]:
    """'2026-27' -> (1 April 2026, 31 March 2027)."""
    quarters = fy_quarters(fy)
    return quarters[0], periods.month_end(quarter_months(quarters[-1])[-1])


@dataclass(frozen=True)
class Due:
    date: date
    confirmed: bool  # the refdata row in force is expert- or CA-confirmed
    source_url: str | None


def due_date(tx: Session, fy: str, gstin: str) -> Due:
    """The annual return's due date: an extension row for the GSTIN's state, then one for all states, else the day in
    `annual.gstr9.due_month_day` of the calendar year the financial year ends in (CGST rule 80(1))."""
    _, end = year_of(fy)
    base = f"annual.gstr9.due.extension.fy{fy.replace('-', '_')}"
    for name in (f"{base}.state_{gstin_state(gstin)}", base):
        first = first_valid_from(tx, name)
        if first is not None:
            on = max(first, end)
            confirmed, url = provenance_on(tx, name, on)
            return Due(date.fromisoformat(str(value_on(tx, name, on)).strip()), confirmed, url or None)
    key = "annual.gstr9.due_month_day"
    month, day = (int(p) for p in str(value_on(tx, key, end)).split("-"))
    confirmed, url = provenance_on(tx, key, end)
    return Due(date(end.year, month, day), confirmed, url or None)


def exempt_limit(tx: Session, fy: str) -> Decimal | None:
    """The turnover up to which GSTR-9 need not be filed for this year, or None when no row covers the year's first day
    (no exemption is on file for it). Callers read whether the row is confirmed and show it as not checked when it is not."""
    try:
        return Decimal(value_on(tx, "annual.gstr9.exempt_turnover_limit", year_of(fy)[0]))
    except RefdataMissing:
        return None


# ---- which returns are filed -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Month:
    start: date
    gstr1: Status
    gstr3b: Status
    iff_filed: bool  # a QRMP month whose IFF was filed (an IFF is optional, so its absence is not a gap)


def returns_of(tx: Session, gstin: str, fy: str) -> list[ReturnInstance]:
    start, end = year_of(fy)
    return [i for i in periods.instances_between(tx, gstin, start, end) if i.form in ("GSTR1", "IFF", "GSTR3B")]


def months(insts: list[ReturnInstance], fy: str, today: date) -> list[Month]:
    """The year's twelve months. A month's GSTR-1 (or GSTR-3B) is the return whose period holds it: the month's own, or
    the QRMP quarter's. `upcoming`: the month has not started. `not_in_kartaa`: no such return here."""
    out = []
    for m in (m for q in fy_quarters(fy) for m in quarter_months(q)):

        def of(form: str) -> Status:
            if m > today:
                return "upcoming"
            hit = [i for i in insts if i.form == form and i.period_start <= m <= i.period_end]
            if not hit:
                return "not_in_kartaa"
            return "filed" if all(i.status == "filed_locked" for i in hit) else "not_filed"

        iff = any(i.form == "IFF" and i.period_start == m and i.status == "filed_locked" for i in insts)
        out.append(Month(m, of("GSTR1"), of("GSTR3B"), iff))
    return out


def not_counted(ms: list[Month]) -> list[str]:
    """What the worksheet leaves out, one line per month and form, in the seller's words."""
    out = []
    for m in ms:
        label = m.start.strftime("%b %Y")
        if m.gstr1 == m.gstr3b == "not_in_kartaa":
            out.append(f"{label} is not in Kartaa")
            continue
        for form, s in (("GSTR-1", m.gstr1), ("GSTR-3B", m.gstr3b)):
            if s == "not_in_kartaa":
                out.append(f"{label} {form} is not in Kartaa")
            elif s == "not_filed":
                out.append(f"{label} {form} is not marked filed")
    return out


# ---- the worksheet (pure) --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    code: str
    label: str
    has_taxable_value: bool
    source: str  # GSTR1 or GSTR3B
    amounts: Amounts
    returns: int  # how many filed returns gave a figure to this line


@dataclass(frozen=True)
class HsnRow:
    hsn: str
    uqc: str
    rate: Decimal
    quantity: Decimal
    amounts: Amounts


@dataclass(frozen=True)
class Worksheet:
    lines: tuple[Line, ...]
    hsn: tuple[HsnRow, ...]
    held_taxable_value: Decimal  # 4A + 4B - 4I + 4J: the turnover hint, this GSTIN's taxable sales in the filed returns
    gstr1_counted: int
    gstr3b_counted: int
    gstr3b_without_worksheet: tuple[str, ...]  # GSTR-3B marked filed with no worksheet here: nothing to add from them


def _amounts(row: dict) -> Amounts:
    return Amounts(*(Decimal(str(row[h] or 0)) for h in HEADS))


@dataclass
class Sums:
    """Adds filed returns into the GSTR-9 lines. `add_gstr1` takes a lock snapshot's rows; `add_gstr3b` takes a
    worksheet version's outward figures and the entries saved with it."""

    totals: dict[str, Amounts] = field(default_factory=lambda: {code: Amounts() for code, *_ in LINES})
    counts: dict[str, int] = field(default_factory=lambda: {code: 0 for code, *_ in LINES})
    hsn: dict[tuple[str, str, Decimal], tuple[Decimal, Amounts]] = field(default_factory=dict)
    gstr1: int = 0
    gstr3b: int = 0

    def _add(self, touched: set[str], code: str, a: Amounts) -> None:
        self.totals[code] = self.totals[code] + a
        touched.add(code)

    def add_gstr1(self, rows: list[dict]) -> None:
        touched: set[str] = set()
        for r in rows:
            section, a = r["section"], _amounts(r)
            if section in ("b2cs", "b2cl"):
                self._add(touched, "4A", a)
            elif section == "cdnur":  # a consumer's note stays inside 4A: a credit note takes away, a debit note adds
                self._add(touched, "4A", -a if r["note_type"] == "C" else a)
            elif section == "b2b":
                self._add(touched, "4B", a)
            elif section == "cdnr":
                self._add(touched, "4I" if r["note_type"] == "C" else "4J", a)
            elif section in ("hsn_b2b", "hsn_b2c"):
                key = (r["hsn"], r["uqc"], Decimal(str(r["rate"])))
                qty, was = self.hsn.get(key, (Decimal(), Amounts()))
                self.hsn[key] = (qty + Decimal(str(r["quantity"] or 0)), was + a)
            # 'docs' (Table 13) and 'eco' (supplies through an operator, already in the tables above) add nothing
        for code in touched:
            self.counts[code] += 1
        self.gstr1 += 1

    def add_gstr3b(self, outward: dict, entries: dict[str, str]) -> None:
        def typed(prefix: str) -> Amounts:
            got = {h: Decimal() for h in HEADS}
            for name, value in entries.items():
                if name.startswith(prefix):
                    got[name.rsplit(".", 1)[1]] += Decimal(value)
            return Amounts(**got)

        touched: set[str] = set()
        self._add(touched, "6A", typed("t4a."))
        self._add(touched, "7", typed("t4b."))
        # Table 9 tax payable: GSTR-3B 3.1(a) + (b) + (d). (a) is the built outward figure, (b) is not built (zero), and
        # (d) is what the seller typed. Tax heads only: Table 9 has no taxable value.
        payable = _amounts({**outward["taxable"], "taxable_value": 0}) + typed("t3_1.d.")
        self._add(touched, "9", Amounts(Decimal(), payable.igst, payable.cgst, payable.sgst, payable.cess))
        for code in touched:
            self.counts[code] += 1
        self.gstr3b += 1

    def result(self, without_worksheet: tuple[str, ...] = ()) -> Worksheet:
        t = self.totals
        lines = tuple(Line(code, label, tv, src, t[code], self.counts[code]) for code, label, tv, src in LINES)
        hsn = tuple(HsnRow(h, u, r, q, a) for (h, u, r), (q, a) in sorted(self.hsn.items()))
        held = t["4A"].taxable_value + t["4B"].taxable_value - t["4I"].taxable_value + t["4J"].taxable_value
        return Worksheet(lines, hsn, held, self.gstr1, self.gstr3b, without_worksheet)


# ---- the worksheet (from the database) -------------------------------------------------------------------------------


def build(tx: Session, insts: list[ReturnInstance]) -> Worksheet:
    """The worksheet from the filed returns among `insts`, in period order."""
    sums = Sums()
    bare: list[str] = []
    for inst in sorted(insts, key=lambda i: (i.period_start, i.form)):
        if inst.status != "filed_locked":
            continue
        if inst.form in ("GSTR1", "IFF"):
            snap = snapshots.latest(tx, inst.id, "lock")
            if snap is not None:
                sums.add_gstr1(snapshots.read_rows(tx, snap.id))
        else:
            version = worksheet.latest_version(tx, inst.id)
            if version is None:
                bare.append(periods.period_label(inst))
                continue
            entry = worksheet.current_entry(tx, inst.id)
            sums.add_gstr3b(version.outward, entry.entry if entry else {})
    return sums.result(tuple(bare))


# ---- what the business said about the year ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Event:
    seq: int
    kind: str
    turnover_band: str | None
    exempt_limit: Decimal | None
    filed_on: date | None
    arn: str | None
    reason: str | None
    returns_not_counted: int | None
    actor_user_id: uuid.UUID
    at: object


@dataclass(frozen=True)
class State:
    turnover: Event | None  # the latest turnover answer
    outcome: Event | None  # the outcome that stands (`filed` or `not_required`), None when none or reopened
    history: tuple[Event, ...]  # every row, oldest first


def _events(tx: Session, gstin: str, fy: str) -> tuple[Event, ...]:
    rows = tx.execute(
        text(
            "select seq, kind, turnover_band, exempt_limit, filed_on, arn, reason, returns_not_counted, actor_user_id, at"
            f" from filing.annual_return_events where {periods.BOUND} and gstin = :g and fy = :fy order by seq"
        ),
        {"g": gstin, "fy": fy},
    ).all()
    return tuple(Event(*r) for r in rows)


def state_of(events: tuple[Event, ...]) -> State:
    turnover = next((e for e in reversed(events) if e.kind == "turnover_declared"), None)
    last = next((e for e in reversed(events) if e.kind != "turnover_declared"), None)
    return State(turnover, last if last is not None and last.kind != "reopened" else None, events)


def state(tx: Session, gstin: str, fy: str) -> State:
    return state_of(_events(tx, gstin, fy))


def _lock(tx: Session, gstin: str, fy: str) -> None:
    tx.execute(
        text("select pg_advisory_xact_lock(hashtextextended('filing.annual:' || :g || ':' || :fy, 0))"),
        {"g": gstin, "fy": fy},
    )


def _write(uow: UnitOfWork, gstin: str, fy: str, kind: str, events: tuple[Event, ...], **cols) -> None:
    eid = uuid.uuid4()
    uow.tx.execute(
        text(
            "insert into filing.annual_return_events (id, business_id, gstin, fy, seq, kind, turnover_band, exempt_limit,"
            " filed_on, arn, reason, returns_not_counted, actor_user_id) values (:id, :b, :g, :fy, :seq, :kind, :band,"
            " :limit, :filed_on, :arn, :reason, :gaps, :u)"
        ),
        {"id": eid, "b": uow.principal.business_id, "g": gstin, "fy": fy, "seq": len(events) + 1, "kind": kind,
         "band": cols.get("band"), "limit": cols.get("limit"), "filed_on": cols.get("filed_on"), "arn": cols.get("arn"),
         "reason": cols.get("reason"), "gaps": cols.get("gaps"), "u": uow.principal.user_id},
    )  # fmt: skip
    # Ids, the year and counts only: no figure, ARN or reason text reaches the audit row from here.
    data = {"fy": fy, "seq": len(events) + 1}
    if cols.get("band"):
        data["turnover_band"] = cols["band"]
    if cols.get("gaps") is not None:
        data["returns_not_counted"] = cols["gaps"]
    audit.record(uow, f"annual_return.{kind}", "annual_return", eid, data=data)


def _ended(fy: str, today: date) -> None:
    if today <= year_of(fy)[1]:
        raise Conflict("year_not_over", "This financial year is not over yet.")


def _open(uow: UnitOfWork, gstin: str, fy: str, today: date) -> tuple[Event, ...]:
    """The year's rows, under its lock, for a writer: the year must be over and have no outcome standing."""
    _ended(fy, today)
    _lock(uow.tx, gstin, fy)
    events = _events(uow.tx, gstin, fy)
    if state_of(events).outcome is not None:
        raise Conflict("outcome_recorded", "This year's annual return is already recorded. Reopen it to change it.")
    return events


def _gaps(tx: Session, gstin: str, fy: str, today: date) -> int:
    """How many of the year's GSTR-1 and GSTR-3B months are not marked filed in Kartaa (a missing month counts twice)."""
    left = ("not_filed", "not_in_kartaa")
    return sum((m.gstr1 in left) + (m.gstr3b in left) for m in months(returns_of(tx, gstin, fy), fy, today))


def declare_turnover(uow: UnitOfWork, gstin: str, fy: str, band: str, today: date) -> State:
    """The owner's own statement of the year's aggregate turnover against the exemption limit. Saving the same answer
    again writes nothing (a retry is safe). Refused when no limit is on file for the year."""
    limit = exempt_limit(uow.tx, fy)
    if limit is None:
        raise Conflict("no_exemption", "There is no turnover exemption on file for this year.")
    events = _open(uow, gstin, fy, today)
    cur = state_of(events).turnover
    if cur is None or cur.turnover_band != band or cur.exempt_limit != limit:
        _write(uow, gstin, fy, "turnover_declared", events, band=band, limit=limit)
    return state(uow.tx, gstin, fy)


def record_filed(uow: UnitOfWork, gstin: str, fy: str, filed_on: date, arn: str, today: date) -> State:
    arn = (arn or "").strip()
    if not arn or len(arn) > ARN_MAX:
        raise Invalid("arn_invalid", "Enter the ARN the portal gave you", field="arn")
    if filed_on > today:
        raise Invalid("filed_on_future", "The filing date cannot be in the future", field="filed_on")
    if filed_on <= year_of(fy)[1]:
        raise Invalid("filed_on_before_year_end", "The filing date cannot be before the financial year ends",
                      field="filed_on")  # fmt: skip
    events = _open(uow, gstin, fy, today)
    _write(uow, gstin, fy, "filed", events, filed_on=filed_on, arn=arn, gaps=_gaps(uow.tx, gstin, fy, today))
    return state(uow.tx, gstin, fy)


def record_not_required(uow: UnitOfWork, gstin: str, fy: str, today: date) -> State:
    """Not required: only on the owner's standing answer that turnover was up to the limit still on file."""
    events = _open(uow, gstin, fy, today)
    limit = exempt_limit(uow.tx, fy)
    cur = state_of(events).turnover
    if limit is None or cur is None or cur.turnover_band != "up_to_limit" or cur.exempt_limit != limit:
        raise Conflict("turnover_not_declared",
                       "First say that your total turnover for the year was up to the exemption limit.")  # fmt: skip
    _write(uow, gstin, fy, "not_required", events, band="up_to_limit", limit=limit,
           gaps=_gaps(uow.tx, gstin, fy, today))  # fmt: skip
    return state(uow.tx, gstin, fy)


def reopen(uow: UnitOfWork, gstin: str, fy: str, reason: str) -> State:
    reason = (reason or "").strip()
    if not reason or len(reason) > REASON_MAX:
        raise Invalid("reason_required", "Say why you are reopening this year", field="reason")
    _lock(uow.tx, gstin, fy)
    events = _events(uow.tx, gstin, fy)
    if state_of(events).outcome is None:
        raise Conflict("no_outcome", "Nothing is recorded for this year, so there is nothing to reopen.")
    _write(uow, gstin, fy, "reopened", events, reason=reason)
    return state(uow.tx, gstin, fy)


# ---- which years to show ---------------------------------------------------------------------------------------------


def years(tx: Session, gstin: str, today: date) -> list[str]:
    """The financial years to list, newest first: from the earlier of last year and the year of the first return in
    Kartaa, to this year. Last year is always there so that a business that joined this year can record its outcome."""
    this = fy_of(today)
    first = tx.execute(
        text(f"select min(period_start) from filing.return_instances where {periods.BOUND} and gstin = :g"
             " and status <> 'superseded'"),
        {"g": gstin},
    ).scalar()  # fmt: skip
    out = [this, previous_fy(this)]
    if first is not None:
        while out[-1] > fy_of(first):  # 'YYYY-YY' sorts by its start year
            out.append(previous_fy(out[-1]))
    return out


def lock_year(tx: Session, gstin: str, fy: str) -> None:
    """The lock every writer of a year's records takes, for callers outside this module (the file cleanup task)."""
    _lock(tx, gstin, fy)


def known_year(tx: Session, gstin: str, fy: str, today: date) -> bool:
    return is_fy(fy) and fy in years(tx, gstin, today)


__all__ = ["BUILDER_VERSION", "LINES", "MAPPING_STATUS", "NOT_BUILT", "Due", "Event", "HsnRow", "Line", "Month", "State",
           "Sums", "Worksheet", "build", "declare_turnover", "due_date", "enabled", "exempt_limit", "known_year", "lock_year", "months",
           "not_counted", "record_filed", "record_not_required", "reopen", "require_enabled", "returns_of", "state", "state_of",
           "year_of", "years"]  # fmt: skip
