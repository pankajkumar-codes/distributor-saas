"""Return instances and assignment (LLD-5 §4, §8; LLD-4 §11, L4-12; HLD §5.4).

One return instance per GSTIN, form and period, created lazily from the filing frequency
(the business module's frequency lookup) and the due dates in refdata (refdata/values/returns.yaml).
Finalize calls `target_return_instance` and then `assert_period_open` in its transaction,
before allocating a number (agreed with Staff 2 (4) for F2).

Every query names the bound business as well as relying on RLS (defence in depth).
"""

import uuid
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.business.interface import (
    add_months,
    filing_frequency_on,
    fy_quarter_label,
    fy_start,
    gstin_state,
    quarter_months,
    quarter_start,
)
from app.modules.refdata import first_valid_from, provenance_on, value_on
from platform_common.clock import Clock
from platform_common.errors import Conflict
from platform_common.ids import uuid7

BOUND = "business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"
Form = Literal["GSTR1", "IFF", "GSTR3B", "PMT06"]
FORM_ORDER = ("IFF", "PMT06", "GSTR1", "GSTR3B")
# Classes an IFF carries: B2B invoices and registered credit notes (LLD-5 §4 step 2).
IFF_CLASSES = ("B2B", "CDNR")


class PeriodLocked(Conflict):
    """The covering return is filed and locked (or unlocked): 409 (LLD-5 §4)."""

    code = "period_locked"  # Conflict is 409


@dataclass(frozen=True)
class ReturnInstance:
    id: uuid.UUID
    gstin: str
    form: Form
    period: str  # 'YYYY-MM' of period_end, as documents.return_period
    period_start: date
    period_end: date
    due_date: date | None  # None only for a quarterly GSTR-3B with no date (state 97)
    status: str
    rolled_forward_from: uuid.UUID | None = None  # L5-4: the locked instance a credit note skipped


@dataclass(frozen=True)
class DocumentRef:
    """A credit note's original, for the audit row only (LLD-5 §4 step 5)."""

    id: uuid.UUID
    doc_number: str
    doc_date: date


@dataclass(frozen=True)
class _Spec:
    form: Form
    frequency: Literal["monthly", "quarterly"]
    start: date
    end: date
    due_key: str


# -- Periods and due dates (pure apart from the refdata reads) ----------------------------


def month_end(first: date) -> date:
    return add_months(first, 1) - timedelta(days=1)


def specs(filer: Literal["monthly", "qrmp"], on: date) -> list[_Spec]:
    """The instances of `on`'s quarter for a filer (LLD-5 §8 ensure_instances)."""
    months = quarter_months(on)
    if filer == "monthly":
        return [
            _Spec(form, "monthly", m, month_end(m), f"due.{form.lower()}.monthly.day")
            for m in months
            for form in ("GSTR1", "GSTR3B")
        ]
    q_start, q_end = months[0], month_end(months[-1])
    return [
        *(_Spec("IFF", "monthly", m, month_end(m), "due.iff.day") for m in months[:-1]),
        *(_Spec("PMT06", "monthly", m, month_end(m), "due.pmt06.day") for m in months[:-1]),
        _Spec("GSTR1", "quarterly", q_start, q_end, "due.gstr1.quarterly.day"),
        _Spec("GSTR3B", "quarterly", q_start, q_end, "due.gstr3b.quarterly"),
    ]


@dataclass(frozen=True)
class Due:
    date: date | None  # None: no date exists (state 97 quarterly GSTR-3B); never a guess
    ref: str
    confirmed: bool  # the refdata row in force is expert- or CA-confirmed
    source_url: str | None


GSTR3B_CATEGORIES = ("category_1", "category_2")  # the 22nd and the 24th (issue #424)


def _extension(tx: Session, spec: _Spec, state: str) -> tuple[str, date] | None:
    """A government extension of this return's due date, if a refdata row holds one (issue #424): first one for the
    GSTIN's state, then one for all states. Keyed by the form, for GSTR-1 and GSTR-3B the filing frequency (a monthly
    December return and a QRMP Oct-Dec return both end in December and are extended separately), and the month the
    period ends; the value is the new date. A row is read on its own first day when that is after the period ends, so
    a row dated from its notification still applies."""
    freq = f".{spec.frequency}" if spec.form in ("GSTR1", "GSTR3B") else ""
    base = f"due.extension.{spec.form.lower()}{freq}.p{spec.end:%Y_%m}"
    for name in (f"{base}.state_{state}", base):
        first = first_valid_from(tx, name)
        if first is not None:
            return name, date.fromisoformat(str(value_on(tx, name, max(first, spec.end))).strip())
    return None


def due_date(tx: Session, spec: _Spec, gstin: str) -> Due:
    """Day N of the month after the period, N from refdata in force on the period's last
    day, unless an extension row moves it. The quarterly GSTR-3B day follows the GSTIN's state
    category; a state in neither category (97) has no due date: date None, never a guess."""
    key = spec.due_key
    state = gstin_state(gstin)
    ext = _extension(tx, spec, state)
    if ext is not None:
        confirmed, url = provenance_on(tx, ext[0], max(first_valid_from(tx, ext[0]), spec.end))
        return Due(ext[1], f"{ext[0]} on {spec.end.isoformat()}", confirmed, url or None)
    if key == "due.gstr3b.quarterly":
        for group in GSTR3B_CATEGORIES:
            states = value_on(tx, f"{key}.{group}.states", spec.end)
            if state in {s.strip() for s in states.split(",")}:
                key = f"{key}.{group}.day"
                break
        else:
            return Due(None, f"{key}.category: no category for state {state}", False, None)
    day = value_on(tx, key, spec.end)
    confirmed, url = provenance_on(tx, key, spec.end)
    following = add_months(spec.end, 1)
    return Due(following.replace(day=day), f"{key} on {spec.end.isoformat()}", confirmed, url or None)


# -- Instances ----------------------------------------------------------------------------

_COLUMNS = "id, gstin, form, return_period, period_start, period_end, due_date, status"


def _instance(r, rolled_forward_from=None) -> ReturnInstance:
    return ReturnInstance(
        r.id, r.gstin, r.form, r.return_period, r.period_start, r.period_end, r.due_date, r.status,
        rolled_forward_from,
    )  # fmt: skip


def get_instance(tx: Session, instance_id: uuid.UUID) -> ReturnInstance | None:
    """This business's instance by id (RLS and the bound business both apply), or None."""
    r = tx.execute(
        text(f"select {_COLUMNS} from filing.return_instances where {BOUND} and id = :id"), {"id": instance_id}
    ).one_or_none()
    return None if r is None else _instance(r)


def created_on(tx: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, date]:
    """The India date Kartaa first made each instance among `ids` (#672). Home counts a return as overdue only when it
    came due on or after this date, so a business that signs up late in a quarter is not told that the quarter's
    earlier months, already past due when it joined, are overdue."""
    if not ids:
        return {}
    rows = tx.execute(
        text(
            "select id, (created_at at time zone 'Asia/Kolkata')::date as created_on from filing.return_instances"
            f" where {BOUND} and id = any(:ids)"
        ),
        {"ids": ids},
    ).all()
    return {r.id: r.created_on for r in rows}


def submitted_on(tx: Session, ids: list[uuid.UUID]) -> dict[uuid.UUID, date]:
    """The IFF instances among `ids` marked submitted on the portal and not filed (#489), with the date the user gave:
    the latest `submitted` or `submission_cleared` event of each decides. A filed or unlocked IFF is not open, so it is
    left out here whatever its events say."""
    if not ids:
        return {}
    rows = tx.execute(
        text(
            "select distinct on (e.instance_id) e.instance_id, e.kind, e.submitted_on from filing.instance_events e"
            " join filing.return_instances r on r.id = e.instance_id and r.business_id = e.business_id"
            f" where e.{BOUND} and e.instance_id = any(:ids) and e.kind in ('submitted', 'submission_cleared')"
            " and r.form = 'IFF' and r.status = 'open'"
            " order by e.instance_id, e.at desc, e.id desc"
        ),
        {"ids": ids},
    ).all()
    return {r.instance_id: r.submitted_on for r in rows if r.kind == "submitted"}


def filer_on(tx: Session, gstin: str, on: date) -> Literal["monthly", "qrmp"]:
    row = filing_frequency_on(tx, gstin, on)
    if row is None:
        raise Conflict("filing_frequency_not_set", "Set your GST filing frequency first")
    return "qrmp" if row.frequency == "quarterly" else "monthly"


def gstr1_period_month(tx: Session, gstin: str, on: date) -> date:
    """First day of the last month of the GSTR-1 return period a document dated `on` belongs to: its own month for
    a monthly filer, the quarter's last month for QRMP. Dated rules that CBIC states "by return period" (the
    B2C-large limit, #362) are looked up on this date, not on the document date. B2CL is never an IFF class, so
    the return is always the GSTR-1 one. Without a filing frequency the document's own month is used. Ignores a
    roll-forward out of a locked return (the document is classified before it is assigned).
    ASSUMPTION (docs/OPEN_QUESTIONS.md OQ-B2CL-1): the portal labels a quarterly return period by its last month;
    not stated in the documents, needs a CA answer or a test-upload check."""
    month = date(on.year, on.month, 1)
    row = filing_frequency_on(tx, gstin, quarter_start(on))
    if row is not None and row.frequency == "quarterly":
        return quarter_months(on)[-1]
    return month


# -- A frequency change (LLD-5 L5-9, issue #476) -------------------------------------------

SUPERSEDED_REASON = "filing frequency changed"


@dataclass(frozen=True)
class Mismatch:
    """A live instance made for the other frequency than the one now in force for its quarter."""

    instance: ReturnInstance
    blocked: bool  # not open, or holds documents or saved work: it can't be superseded


def has_work(tx: Session, ids: list[uuid.UUID]) -> set[uuid.UUID]:
    """The instances among `ids` that hold an assigned document (current or cancelled), an IFF running total, a
    GSTR-3B worksheet entry or a Table 13 confirmation: superseding them would hide what the user did."""
    if not ids:
        return set()
    rows = tx.execute(
        text(
            f"select return_instance_id as id from filing.v_supply_lines where {BOUND} and return_instance_id = any(:ids)"
            f" union select return_instance_id from sales.v_cancelled_documents where {BOUND}"
            " and return_instance_id = any(:ids)"
            f" union select id from filing.return_instances where {BOUND} and id = any(:ids) and iff_b2b_taxable > 0"
            f" union select instance_id from filing.worksheet_entries where {BOUND} and instance_id = any(:ids)"
            f" union select instance_id from filing.table13_confirmations where {BOUND} and instance_id = any(:ids)"
        ),
        {"ids": ids},
    ).all()
    return {r.id for r in rows}


def mismatched(tx: Session, gstin: str, start: date, end: date | None = None) -> list[Mismatch]:
    """Live instances from the quarter of `start` on (to `end`, if given) whose filer frequency differs from the
    one now in force for their quarter. A quarter with no frequency in force is left alone."""
    rows = tx.execute(
        text(
            f"select {_COLUMNS}, filer_frequency from filing.return_instances where {BOUND} and gstin = :g"
            " and status <> 'superseded' and period_start >= :s and (cast(:e as date) is null or period_start <= :e)"
            " order by period_start, form"
        ),
        {"g": gstin, "s": quarter_start(start), "e": end},
    ).all()
    filers: dict[date, str | None] = {}
    out: list[ReturnInstance] = []
    for r in rows:
        q = quarter_start(r.period_start)
        if q not in filers:
            row = filing_frequency_on(tx, gstin, q)
            filers[q] = None if row is None else ("qrmp" if row.frequency == "quarterly" else "monthly")
        if filers[q] is not None and r.filer_frequency != filers[q]:
            out.append(_instance(r))
    work = has_work(tx, [i.id for i in out])
    return [Mismatch(i, i.status != "open" or i.id in work) for i in out]


def supersede(tx: Session, instances: list[ReturnInstance], actor: uuid.UUID | None) -> tuple[list[uuid.UUID], list[ReturnInstance]]:
    """Mark open, empty instances superseded, each with its event in the same transaction (the status guard
    refuses the change otherwise). The rows stay; reads skip them. Each is locked FOR UPDATE and checked again
    once locked (finalize assigns under FOR SHARE, so a document assigned meanwhile is seen): returns the ids
    superseded and the instances that turned out to hold work or to be no longer open, left as they are."""
    locked = [
        inst for inst in instances
        if tx.execute(
            text(f"select 1 from filing.return_instances where {BOUND} and id = :i and status = 'open' for update"),
            {"i": inst.id},
        ).first() is not None
    ]
    work = has_work(tx, [i.id for i in locked])
    blocked = [i for i in instances if i not in locked or i.id in work]
    done = []
    for inst in locked:
        if inst.id in work:
            continue
        done.append(inst.id)
        tx.execute(
            text(
                "insert into filing.instance_events (id, business_id, instance_id, kind, reason, actor_user_id)"
                " values (:i, nullif(current_setting('app.tenant_id', true), '')::uuid, :n, 'superseded', :r, :u)"
            ),
            {"i": uuid7(), "n": inst.id, "r": SUPERSEDED_REASON, "u": actor},
        )
        tx.execute(
            text(
                "update filing.return_instances set status = 'superseded', status_changed_at = now()"
                f" where {BOUND} and id = :i"
            ),
            {"i": inst.id},
        )
    return done, blocked


def ensure_instances(tx: Session, gstin: str, on: date) -> list[ReturnInstance]:
    """Create `on`'s quarter's instances if missing (two callers at once both succeed:
    ON CONFLICT DO NOTHING) and return them, in period and form order. Open, empty instances made for the
    other frequency (the frequency changed after they were made) are superseded first (issue #476); ones
    that hold work stay, and the frequency route refuses a change that would hit them."""
    filer = filer_on(tx, gstin, quarter_start(on))
    stale = mismatched(tx, gstin, quarter_start(on), month_end(quarter_months(on)[-1]))
    # All or nothing for the quarter: a half-replaced quarter would mix the two frequencies' returns.
    if stale and not any(m.blocked for m in stale):
        nested = tx.begin_nested()
        _, blocked = supersede(tx, [m.instance for m in stale], None)
        if blocked:  # a document was assigned meanwhile: leave the quarter as it was
            nested.rollback()
        else:
            nested.commit()
    for spec in specs(filer, on):
        due = due_date(tx, spec, gstin)
        tx.execute(
            text(
                "insert into filing.return_instances (id, business_id, gstin, form, frequency, filer_frequency,"
                " period_start, period_end, return_period, due_date, due_date_ref)"
                " values (:id, nullif(current_setting('app.tenant_id', true), '')::uuid, :g, :form, :freq, :filer,"
                " :start, :end, :period, :due, :ref)"
                " on conflict (business_id, gstin, form, period_start) where status <> 'superseded' do nothing"
            ),
            dict(id=uuid7(), g=gstin, form=spec.form, freq=spec.frequency, filer=filer, start=spec.start,
                 end=spec.end, period=spec.end.strftime("%Y-%m"), due=due.date, ref=due.ref),
        )  # fmt: skip
    return instances_between(tx, gstin, quarter_start(on), month_end(quarter_months(on)[-1]))


def instances_between(tx: Session, gstin: str | None, start: date, end: date) -> list[ReturnInstance]:
    rows = tx.execute(
        text(
            f"select {_COLUMNS} from filing.return_instances where {BOUND} and status <> 'superseded'"
            " and (cast(:g as text) is null or gstin = :g) and period_start between :s and :e"
        ),
        {"g": gstin, "s": start, "e": end},
    ).all()
    return sorted((_instance(r) for r in rows), key=lambda i: (i.period_start, FORM_ORDER.index(i.form), i.gstin))


def _lock(tx: Session, gstin: str, form: str, start: date, mode: str):
    """The live instance row, locked; created first (with its quarter) if missing."""
    sql = text(
        f"select {_COLUMNS}, iff_b2b_taxable from filing.return_instances where {BOUND}"
        " and gstin = :g and form = :f and period_start = :s and status <> 'superseded' " + mode
    )
    args = {"g": gstin, "f": form, "s": start}
    r = tx.execute(sql, args).one_or_none()
    if r is None:
        ensure_instances(tx, gstin, start)
        r = tx.execute(sql, args).one()
    return r


def _covering(
    tx: Session, gstin: str, kind: str, on: date, supply_class: str, taxable_value: Decimal | None, today: date
) -> ReturnInstance:
    """LLD-5 §4 steps 1-3: the instance covering `on` for this document, locked FOR SHARE
    (FOR UPDATE on an IFF that takes an invoice, which serialises the cap per IFF)."""
    filer = filer_on(tx, gstin, quarter_start(on))
    months = quarter_months(on)
    month = date(on.year, on.month, 1)
    if filer == "monthly":
        return _instance(_lock(tx, gstin, "GSTR1", month, "for share"))
    if supply_class in IFF_CLASSES and month != months[-1]:
        takes_cap = kind == "invoice"
        if takes_cap and taxable_value is None:
            raise ValueError("taxable_value is required for a QRMP B2B invoice in an IFF month (L5-3)")
        iff = _lock(tx, gstin, "IFF", month, "for update" if takes_cap else "for share")
        fits = not takes_cap or iff.iff_b2b_taxable + taxable_value <= value_on(tx, "iff.max_taxable_value", on)
        if iff.status == "open" and today <= iff.due_date and fits:  # an IFF always has a date
            if takes_cap:
                tx.execute(
                    text(
                        f"update filing.return_instances set iff_b2b_taxable = iff_b2b_taxable + :v"
                        f" where {BOUND} and id = :id"
                    ),
                    {"v": taxable_value, "id": iff.id},
                )
            return _instance(iff)
    return _instance(_lock(tx, gstin, "GSTR1", months[0], "for share"))


_LOCKED_TREATMENT = {
    "invoice": "filing.locked_return_treatment",
    "credit_note": "filing.credit_note_locked_treatment",
    "debit_note": "filing.credit_note_locked_treatment",
    "marketplace_credit_note": "filing.mp_credit_note_locked_treatment",
}


UPLOADED_INVOICE_KEY = "filing.uploaded_invoice_locked_treatment"


def missed_invoice_last_date(tx: Session, doc_date: date, today: date) -> date:
    """CGST Act s.37(3): a missed invoice can be reported up to 30 November after the end of its financial year
    (refdata filing.missed_invoice_deadline_month_day; the annual-return limb is not checked, as for credit notes)."""
    month, day = (int(p) for p in str(value_on(tx, "filing.missed_invoice_deadline_month_day", today)).split("-"))
    return date(fy_start(doc_date).year + 1, month, day)  # the FY ends in March of the next year


def target_return_instance(
    tx: Session,
    gstin: str,
    kind: Literal["invoice", "credit_note", "debit_note", "marketplace_credit_note"],
    doc_date: date,
    supply_class: str,
    original: DocumentRef | None = None,
    *,
    taxable_value: Decimal | None = None,
    today: date | None = None,
    uploaded: bool = False,
) -> ReturnInstance:
    """The return a document is assigned to, set once at finalize (LLD-5 §4, HLD §5.4).
    `taxable_value`: the invoice's taxable total, for the IFF cap (L5-3). Raises
    PeriodLocked when the covering return is not open and the dated treatment row
    (`filing.locked_return_treatment` for invoices, `filing.credit_note_locked_treatment`
    for credit and debit notes, L5-4) does not roll it forward to an open return covering today. A debit note is
    reported in the return of the month it is issued (GSTR-1 FAQ 17), so it takes the notes' treatment (#462).
    A marketplace credit note (`marketplace_credit_note`, R1b) is reported in the return of the month it is issued too
    (s.34(2)), so it rolls forward under its own row, `filing.mp_credit_note_locked_treatment` (CA go-live queue,
    CA-1 (d), D-124); it joins the open return for today like any rolled-forward note. No marketplace path calls
    it yet. `uploaded` (#874): an invoice from an upload, which may roll forward under
    `filing.uploaded_invoice_locked_treatment` up to the s.37(3) last date."""
    today = today or Clock().today()
    inst = _covering(tx, gstin, kind, doc_date, supply_class, taxable_value, today)
    if inst.status == "open":
        return inst
    key = _LOCKED_TREATMENT[kind]
    # #874: an invoice the seller issued earlier and uploads now (a missed invoice) may go in a later GSTR-1 until the
    # s.37(3) last date; one made in Kartaa today but dated into a filed month stays refused (backdating, H-2).
    if kind == "invoice" and uploaded and first_valid_from(tx, UPLOADED_INVOICE_KEY) is not None \
            and first_valid_from(tx, UPLOADED_INVOICE_KEY) <= today:
        key = UPLOADED_INVOICE_KEY if today <= missed_invoice_last_date(tx, doc_date, today) else key
    # The treatment in force when the document is finalized (today), not on its date.
    if value_on(tx, key, today) == "roll_forward":
        now = _covering(tx, gstin, kind, today, supply_class, taxable_value, today)
        if now.status == "open" and now.id != inst.id:
            return ReturnInstance(**{**now.__dict__, "rolled_forward_from": inst.id})
    # GSTR-1A FAQ Q1-Q4 (#858): GSTR-1A until that month's GSTR-3B is filed, then an amendment in a later GSTR-1.
    raise PeriodLocked("period_locked", f"Your {_label(inst)} return is already filed. Before you file GSTR-3B for"
                       " that month, correct it in GSTR-1A. After that, correct it as an amendment in a later GSTR-1.")


def assert_period_open(tx: Session, instance_id: uuid.UUID) -> None:
    """FOR SHARE on the instance (mark filed and unlock take FOR UPDATE, so finalize and
    lock serialise); raises PeriodLocked unless it is open."""
    r = tx.execute(
        text(f"select {_COLUMNS} from filing.return_instances where {BOUND} and id = :id for share"),
        {"id": instance_id},
    ).one_or_none()
    if r is None:
        raise LookupError(f"return instance {instance_id} is not this business's")
    if r.status != "open":
        raise PeriodLocked("period_locked", f"Your {_label(_instance(r))} return is already filed.")


def _label(inst: ReturnInstance) -> str:
    form = {"GSTR1": "GSTR-1", "IFF": "IFF", "GSTR3B": "GSTR-3B", "PMT06": "PMT-06"}[inst.form]
    return f"{form} {period_label(inst)}"


_DUE_KEY = {
    ("GSTR1", "monthly"): "due.gstr1.monthly.day",
    ("GSTR1", "quarterly"): "due.gstr1.quarterly.day",
    ("GSTR3B", "monthly"): "due.gstr3b.monthly.day",
    ("GSTR3B", "quarterly"): "due.gstr3b.quarterly",
    ("IFF", "monthly"): "due.iff.day",
    ("PMT06", "monthly"): "due.pmt06.day",
}


def due_now(tx: Session, inst: ReturnInstance) -> Due:
    """The due date from refdata as it stands now (an extension is a dated refdata row,
    so reads show it without touching stored instances)."""
    freq = "quarterly" if inst.period_start.month != inst.period_end.month else "monthly"
    spec = _Spec(inst.form, freq, inst.period_start, inst.period_end, _DUE_KEY[(inst.form, freq)])
    return due_date(tx, spec, inst.gstin)


FORM_NAMES = {"GSTR1": "GSTR-1", "GSTR3B": "GSTR-3B"}


def due_summary(tx: Session, gstin: str | None, start: date, end: date) -> str | None:
    """'GSTR-1 11-12-2026, GSTR-3B 20-12-2026': the due dates of the period's GSTR-1 and GSTR-3B returns that exist,
    from refdata as it stands now (issue #424). None when there is none to name (the screen says to check the portal)."""
    if gstin is None:
        return None
    parts = []
    for inst in instances_between(tx, gstin, start, end):
        if inst.form in FORM_NAMES and inst.period_end <= end:
            d = due_now(tx, inst).date
            if d is not None:
                parts.append(f"{FORM_NAMES[inst.form]} {d:%d-%m-%Y}")
    return ", ".join(parts) or None


def period_key(inst: ReturnInstance) -> str:
    """'2026-10' for a month; '2026-Q3' for a quarter (FY start year, Q1 = Apr-Jun)."""
    if inst.period_start.month == inst.period_end.month:
        return inst.period
    return fy_quarter_label(inst.period_start)


def period_label(inst: ReturnInstance) -> str:
    if inst.period_start.month == inst.period_end.month:
        return f"{inst.period_start:%b %Y}"
    return f"{inst.period_start:%b}–{inst.period_end:%b %Y}"
