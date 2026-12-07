"""Where one business stands on its returns, for the client view (docs/CA_WORKSPACE.md, D-135).

Read only, in the bound business: returns that "Your GST filing" has not created yet are worked out from the
frequency in force at each quarter's start and the due-date refdata, the same rules `ensure_instances` uses
(D-106), and nothing is inserted. Every query names the bound business, as in periods.
"""

from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy.orm import Session

from app.modules.business.interface import add_months, filing_frequency_on, get_profile, quarter_start

from . import periods

QUARTERS = 4  # this quarter and the three before it (spec rule 2)
SOON_DAYS = 7  # "Due this week": due today or within the next 7 days (spec rule 5)
FORM_NAMES = {"GSTR1": "GSTR-1", "GSTR3B": "GSTR-3B", "IFF": "IFF", "PMT06": "PMT-06"}
DONE = ("filed_locked", "skipped")  # rule 4; an IFF marked submitted counts too, an unlocked return does not


@dataclass(frozen=True)
class DueReturn:
    instance_id: str | None  # None: "Your GST filing" has not made this return's row yet
    form: str
    form_name: str
    period_label: str
    due_date: date | None  # None: no date exists (quarterly GSTR-3B, state in neither group)


@dataclass(frozen=True)
class ClientStatus:
    gstin: str | None
    filing_frequency: Literal["monthly", "quarterly"] | None
    status: Literal["overdue", "due_soon", "on_track", "setup_needed"]
    overdue: tuple[DueReturn, ...]  # oldest due date first
    next_due: DueReturn | None
    days_to_next_due: int | None


def _expected(tx: Session, gstin: str, today: date) -> list[tuple[periods.ReturnInstance | None, str, str, date, date, date | None]]:
    """(row or None, form, period label, period start, period end, due date) for every return of the last QUARTERS
    quarters whose period has started, read only: existing rows where "Your GST filing" made them, otherwise
    worked out from the frequency in force at the quarter's start and the due-date refdata (as ensure_instances)."""
    first = add_months(quarter_start(today), -3 * (QUARTERS - 1))
    rows = {(r.form, r.period_start, r.period_end): r for r in periods.instances_between(tx, gstin, first, today)}
    out = []
    for i in range(QUARTERS):
        q = add_months(first, 3 * i)
        if filing_frequency_on(tx, gstin, q) is None:
            continue  # no frequency chosen yet for this quarter: no returns (as list_returns)
        for spec in periods.specs(periods.filer_on(tx, gstin, q), q):
            if spec.start > today:
                continue
            row = rows.get((spec.form, spec.start, spec.end))
            inst = row or periods.ReturnInstance(None, gstin, spec.form, spec.end.strftime("%Y-%m"), spec.start, spec.end, None, "open")
            due = periods.due_now(tx, inst).date
            out.append((row, spec.form, periods.period_label(inst), spec.start, spec.end, due))
    return out


def pending_periods(tx: Session, gstin: str, today: date) -> list[tuple[DueReturn, date, date]]:
    """(return, period start, period end) for every return of the last QUARTERS quarters whose period has started and
    that is not filed, skipped or (an IFF) marked submitted (spec rules 2 to 4). The due-date reminder emails read this
    too (#616)."""
    expected = _expected(tx, gstin, today)
    submitted = periods.submitted_on(tx, [r.id for r, *_ in expected if r is not None and r.form == "IFF"])
    return [
        (DueReturn(None if row is None else str(row.id), form, FORM_NAMES[form], label, due), start, end)
        for row, form, label, start, end, due in expected
        if not (row is not None and (row.status in DONE or row.id in submitted))
    ]


def client_status(tx: Session, today: date) -> ClientStatus:
    """The bound business's next return due, its overdue returns and one status (spec rules 2 to 5)."""
    profile = get_profile(tx)
    gstin = None if profile is None else profile.gstin
    current = None if gstin is None else filing_frequency_on(tx, gstin, today)
    if gstin is None or current is None:
        return ClientStatus(gstin, None if current is None else current.frequency, "setup_needed", (), None, None)
    pending = [r for r, _start, _end in pending_periods(tx, gstin, today)]
    overdue = sorted((p for p in pending if p.due_date is not None and p.due_date < today), key=lambda p: p.due_date)
    upcoming = sorted((p for p in pending if p.due_date is not None and p.due_date >= today), key=lambda p: p.due_date)
    nxt = upcoming[0] if upcoming else None
    days = None if nxt is None else (nxt.due_date - today).days
    status = "overdue" if overdue else "due_soon" if days is not None and days <= SOON_DAYS else "on_track"
    return ClientStatus(gstin, current.frequency, status, tuple(overdue), nxt, days)
