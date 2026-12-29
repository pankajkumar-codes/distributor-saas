"""A marketplace's own GSTR-1 summary (#910): Amazon's Ready-to-File GSTR-1 workbook and Flipkart's GSTR Return Report.

Read as a check only, never as sales: the sales come from the marketplace's sales reports, and GSTR-1's check C-25 compares
the two totals, so a report or a row that never reached the return shows up. Kept from the file:

- the totals: Flipkart's "Section 3 in GSTR-8" sheet (what Flipkart itself reports on the portal), Amazon's HSN Summary;
- the marketplace's GSTIN, which neither sales report has (filing uses it until the seller enters one);
- how many amended rows Flipkart lists (sheets 10A and 10B: sales of an earlier month it corrected). Kartaa names them and
  never files them.

No cell says which month a file covers, so the month comes from the file's name, as the marketplace names it. A Flipkart
file with another name is placed by its invoice series, once the sales those numbers belong to are added.

Pure functions first (`find`, `parse`, `period_in`), then the store. Cell values never reach a log or an audit row.
"""

import io
import re
import uuid
import zipfile
from calendar import month_abbr, monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import text
from sqlalchemy.orm import Session

from platform_common import audit
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from .marketplace_documents import paisa
from .parsing import FileRejected, read_table, sheet_names
from .parsing.files import MAX_FILE_BYTES

SECTIONS = ("amazon", "flipkart")
NAMES = {"amazon": "Amazon", "flipkart": "Flipkart"}
GSTR8, SERIES = "section 3 in gstr-8", "section 13 in gstr-1"
AMENDED = ("section 10a(1) in gstr-1", "section 10b(1) in gstr-1")
B2B, B2B_NOTES = "b2b", "b2b cn (cdnr)"
_MONTH = {name.lower(): n for n, name in enumerate(month_abbr) if name}
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATED = re.compile(rf"(?<![a-z]){_MON}[ _,-]+(?:(\d{{1,2}})[ _,-]+)?(\d{{4}})(?!\d)", re.I)
_RANGE = re.compile(rf"(?<![a-z]){_MON}[ _-]+(?:to[ _-]+)?{_MON}[ _,-]+(\d{{4}})(?!\d)", re.I)
_MEESHO_GST = re.compile(r"(?<![a-z])gst_\d+_(\d{1,2})_(\d{4})(?!\d)", re.I)
_GSTIN = re.compile(r"^[0-9A-Z]{15}$")
_UNIT = re.compile(r"^[A-Z]{2,8}$")


@dataclass(frozen=True)
class Found:
    marketplace: str
    workbook: bytes
    names: tuple[str, ...]  # the upload's name, and the workbook's own when it came in a zip


@dataclass(frozen=True)
class Summary:
    marketplace: str
    gstin: str
    period: tuple[date, date] | None
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    operator_gstin: str | None = None
    series_numbers: tuple[str, ...] = ()  # the first and last number of each invoice series the file lists
    amended_rows: int = 0
    amended_periods: str | None = None
    unit: str | None = None  # the one unit (UQC) the file states for its sales (#934)
    no_b2b: bool | None = None  # whether the file lists no sale or note to a registered buyer; None when it can't tell


def marketplace_of(workbook: bytes) -> str | None:
    """Whose GSTR-1 summary a workbook is, from its sheet names, or None."""
    try:
        sheets = {s.strip().casefold() for s in sheet_names(workbook)}
    except (FileRejected, Exception):  # noqa: BLE001 - anything unreadable is just not one
        return None
    if {"b2c small", "hsn summary"} <= sheets:
        return "amazon"
    return "flipkart" if GSTR8 in sheets else None


def find(file_name: str, data: bytes) -> Found | None:
    """The summary in an upload: the workbook, or a zip that holds only it."""
    low = file_name.lower()
    if low.endswith(".xlsx"):
        market = marketplace_of(data)
        return Found(market, data, (file_name,)) if market else None
    if not low.endswith(".zip"):
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = [i for i in z.infolist() if not i.is_dir()]
            if len(files) != 1 or not files[0].filename.lower().endswith(".xlsx") or files[0].file_size > MAX_FILE_BYTES:
                return None
            inner, name = z.read(files[0]), files[0].filename.rsplit("/", 1)[-1]
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError):
        return None
    market = marketplace_of(inner)
    return Found(market, inner, (name, file_name)) if market else None


def period_in(name: str) -> tuple[date, date] | None:
    """The whole months a file's name covers ("Aug 1 2026 To Aug 31 2026", "GSTR1-JULY-SEPTEMBER-2026-..."), or None when
    it names none, or only part of a month."""
    if m := _RANGE.search(name):
        (from_mon, to_mon, y) = m.groups()
        first, last, year = _MONTH[from_mon.lower()], _MONTH[to_mon.lower()], int(y)
        start, end = date(year, first, 1), date(year, last, 1)
    else:
        hits = [(date(int(y), _MONTH[mon.lower()], 1), day) for mon, day, y in _DATED.findall(name)]
        if not hits:
            return None
        (start, from_day), (end, to_day) = hits[0], hits[-1]
        if (from_day and int(from_day) != 1) or (to_day and (len(hits) == 1 or int(to_day) != _last(end).day)):
            return None
    return (start, _last(end)) if start <= end else None


def months_in(*names: str) -> list[str]:
    """The calendar months (YYYY-MM) the first of these names that has any covers, or []. Meesho names its report
    gst_<supplier>_<month>_<year>."""
    for name in names:
        if m := _MEESHO_GST.search(name):
            month, year = m.groups()
            if int(month) in _MONTH.values():
                return [f"{year}-{int(month):02d}"]
        if (period := period_in(name)) is not None:
            (start, end), found = period, []
            while start <= end:
                found.append(f"{start:%Y-%m}")
                start = _last(start) + timedelta(days=1)
            return found
    return []


def _last(month: date) -> date:
    return month.replace(day=monthrange(month.year, month.month)[1])


def _head(cell: str) -> str:
    return " ".join(cell.split()).casefold()


def _rows(workbook: bytes, sheet: str, first: str) -> list[dict[str, str]]:
    """A sheet's rows as {header: cell}, from the header row on (the row whose first cell is `first`)."""
    real = {s.strip().casefold(): s for s in sheet_names(workbook)}.get(sheet)
    if real is None:
        return []
    rows = read_table(workbook, "summary.xlsx", sheet=real).rows
    at = next((n for n, r in enumerate(rows) if r and _head(r[0]) == first), None)
    if at is None:
        raise FileRejected("the sheet's columns aren't the marketplace's summary")
    head = [_head(c) for c in rows[at]]
    return [dict(zip(head, r, strict=False)) for r in rows[at + 1:] if any(c.strip() for c in r)]


def _total(rows: list[dict[str, str]], column: str) -> Decimal:
    try:
        total = sum((Decimal(cell) for r in rows if (cell := r[column].strip().replace(",", ""))), Decimal())
        if total.is_finite():
            return paisa(total) + 0  # + 0: a tiny negative from the file's own arithmetic is 0.00, not -0.00
    except (KeyError, InvalidOperation):
        pass
    raise FileRejected("the sheet's columns aren't the marketplace's summary")


def _one_gstin(values) -> str | None:
    """The one GSTIN in `values`; None when there is none, or more than one (never guessed)."""
    found = {v.strip().upper() for v in values if v and v.strip()}
    return next(iter(found)) if len(found) == 1 and _GSTIN.match(next(iter(found))) else None


def _one_unit(values) -> str | None:
    """The one unit code in `values` ("PCS", or "PCS-PIECES" as the portal writes it); None when there is none, more than
    one, or a row without one (never guessed)."""
    found = {(v or "").split("-", 1)[0].strip().upper() for v in values}
    return next(iter(found)) if len(found) == 1 and _UNIT.match(next(iter(found))) else None


def _no_b2b(book: bytes) -> bool | None:
    """Whether Amazon's sheets of sales and notes to registered buyers are both there and both without a row."""
    if not {B2B, B2B_NOTES} <= {s.strip().casefold() for s in sheet_names(book)}:
        return None
    try:
        return not any(_rows(book, sheet, "gstin/uin of recipient") for sheet in (B2B, B2B_NOTES))
    except FileRejected:
        return None


class OtherGstin(Exception):
    """The summary is for another GSTIN than the business's."""


def parse(found: Found, own_gstin: str) -> Summary:
    """The summary's figures for `own_gstin`. Raises FileRejected for a layout that isn't the marketplace's, OtherGstin when
    the file is only about another GSTIN."""
    period = next((p for p in map(period_in, found.names) if p), None)
    return (_flipkart if found.marketplace == "flipkart" else _amazon)(found.workbook, own_gstin.strip().upper(), period)


def _own(rows: list[dict[str, str]], own: str) -> list[dict[str, str]]:
    return [r for r in rows if r.get("gstin", "").strip().upper() == own]


def _flipkart(book: bytes, own: str, period) -> Summary:
    every = _rows(book, GSTR8, "gstin")
    rows = _own(every, own)
    if every and not rows:
        raise OtherGstin
    series = _own(_rows(book, SERIES, "gstin"), own)
    amended = [r for sheet in AMENDED for r in _own(_rows(book, sheet, "gstin"), own)]
    ends = {r.get(c, "").strip() for r in series for c in ("invoice series from", "invoice series to")} - {""}
    return Summary(
        "flipkart", own, period, _total(rows, "net taxable value"), _total(rows, "igst amount rs."),
        _total(rows, "cgst amount rs."), _total(rows, "sgst amount rs."),
        operator_gstin=_one_gstin(r.get("gstin of flipkart.com") for r in rows),
        series_numbers=tuple(sorted(ends)), amended_rows=len(amended),
        amended_periods=", ".join(sorted({r.get("amended period", "").strip() for r in amended} - {""})) or None)


def _amazon(book: bytes, own: str, period) -> Summary:
    seller = _rows(book, "gstin", "merchant gstin")
    if not seller or seller[0].get("merchant gstin", "").strip().upper() != own:
        raise OtherGstin
    rows = _rows(book, "hsn summary", "hsn")
    operators = [r.get("e-commerce gstin") for sheet, first in (("b2b", "gstin/uin of recipient"), ("b2c small", "type"),
                                                               ("b2c large", "invoice number"))
                 for r in _rows(book, sheet, first)]
    return Summary("amazon", own, period, _total(rows, "taxable value"), _total(rows, "integrated tax amount"),
                   _total(rows, "central tax amount"), _total(rows, "state/ut tax amount"),
                   operator_gstin=_one_gstin(operators), unit=_one_unit(r.get("uqc") for r in rows),
                   no_b2b=_no_b2b(book))


def store(uow: UnitOfWork, upload_id: uuid.UUID, s: Summary) -> None:
    """Keeps an upload's summary once (a redelivered job adds nothing). Read again by a later version (D-218), the same file
    gives the unit and `no_b2b` an earlier one didn't read; nothing already kept is changed."""
    start, end = s.period or (None, None)
    uow.tx.execute(
        text("insert into imports.marketplace_summaries (id, business_id, upload_id, marketplace, gstin, period_start,"
             " period_end, series_numbers, operator_gstin, taxable_value, igst, cgst, sgst, amended_rows,"
             " amended_periods, unit, no_b2b) values (:i, :b, :u, :m, :g, :ps, :pe, :sn, :o, :t, :ig, :cg, :sg, :ar, :ap, :un, :nb)"
             " on conflict (upload_id) do update set unit = coalesce(marketplace_summaries.unit, excluded.unit),"
             " no_b2b = coalesce(marketplace_summaries.no_b2b, excluded.no_b2b)"
             " where (marketplace_summaries.unit is null and excluded.unit is not null)"
             " or (marketplace_summaries.no_b2b is null and excluded.no_b2b is not null)"),
        {"i": uuid7(), "b": uow.principal.business_id, "u": upload_id, "m": s.marketplace, "g": s.gstin, "ps": start,
         "pe": end, "sn": list(s.series_numbers), "o": s.operator_gstin, "t": s.taxable_value, "ig": s.igst,
         "cg": s.cgst, "sg": s.sgst, "ar": s.amended_rows, "ap": s.amended_periods,
         "un": s.unit, "nb": s.no_b2b})
    audit.record(uow, "imports.marketplace_summary_read", "upload", upload_id,
                 data={"marketplace": s.marketplace, "dated": s.period is not None, "amended_rows": s.amended_rows})


_BOUND = "business_id = nullif(current_setting('app.tenant_id', true), '')::uuid"


def saved(tx: Session) -> list[Summary]:
    """The bound business's summaries, the newest of each marketplace and period. One whose file name gave no month takes
    the month of the sales its invoice series name, when those added are all in one month; else it has no period."""
    rows = tx.execute(text(
        "select marketplace, gstin, period_start, period_end, taxable_value, igst, cgst, sgst, operator_gstin, series_numbers,"
        f" amended_rows, amended_periods from imports.marketplace_summaries where {_BOUND}"
        " order by created_at desc, id desc")).all()
    out: dict[tuple, Summary] = {}
    for r in rows:
        period = (r.period_start, r.period_end) if r.period_start else _by_series(tx, r)
        found = Summary(r.marketplace, r.gstin, period, r.taxable_value, r.igst, r.cgst, r.sgst, r.operator_gstin,
                        tuple(r.series_numbers), r.amended_rows, r.amended_periods)
        out.setdefault((r.marketplace, period or tuple(r.series_numbers)), found)
    return list(out.values())


def _by_series(tx: Session, r) -> tuple[date, date] | None:
    if not r.series_numbers:
        return None
    months = tx.execute(
        text(f"select distinct date_trunc('month', doc_date)::date as month from imports.v_filing_lines where {_BOUND} and marketplace = :m"
             " and gstin = :g and doc_kind = 'invoice' and doc_number = any(:n) limit 2"),
        {"m": r.marketplace, "g": r.gstin, "n": list(r.series_numbers)}).all()
    return (months[0].month, _last(months[0].month)) if len(months) == 1 else None


def operator_gstin(tx: Session, marketplace: str) -> str | None:
    """The marketplace's GSTIN as its newest summary states it, or None."""
    return tx.execute(
        text(f"select operator_gstin from imports.marketplace_summaries where {_BOUND} and marketplace = :m"
             " and operator_gstin is not null order by created_at desc, id desc limit 1"), {"m": marketplace}).scalar()


def unit(tx: Session, marketplace: str) -> str | None:
    """The unit the marketplace's newest summary that states one gives for its sales, or None (#934)."""
    return tx.execute(
        text(f"select unit from imports.marketplace_summaries where {_BOUND} and marketplace = :m and unit is not null"
             " order by created_at desc, id desc limit 1"), {"m": marketplace}).scalar()


def notes(uow: UnitOfWork, upload_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """What each summary upload was used for, in a sentence for the uploads list."""
    if not upload_ids:
        return {}
    rows = uow.tx.execute(
        text("select upload_id, marketplace, period_start, period_end, series_numbers from imports.marketplace_summaries"
             " where business_id = :b and upload_id = any(:ids)"),
        {"b": uow.principal.business_id, "ids": list(upload_ids)}).all()
    return {r.upload_id: _note(r) for r in rows}


def _note(r) -> str:
    who = NAMES[r.marketplace]
    if r.period_start:
        return (f"Read {who}'s own GSTR-1 summary for {period_name(r.period_start, r.period_end)}. Kartaa compares it with"
                f" your {who} sales on the return, and never adds it to them.")
    if r.series_numbers:
        return (f"Read {who}'s own GSTR-1 summary. Its file name doesn't say the month, so Kartaa finds it from the invoice"
                f" numbers once that month's {who} sales are added, and then compares the two.")
    return (f"Read {who}'s own GSTR-1 summary, but its file name doesn't say the month, so it can't be compared. Upload it"
            " again with the month and year in its name, such as October 2026.")


def period_name(start: date, end: date) -> str:
    return f"{end:%B %Y}" if (start.year, start.month) == (end.year, end.month) else f"{start:%B} to {end:%B %Y}"


def months_without_b2b(tx: Session, months: list[str]) -> set[str]:
    """Which of these months (YYYY-MM) Amazon's own workbook shows without a sale or note to a registered buyer, by the
    newest workbook that covers the month and can tell."""
    rows = tx.execute(text(
        f"select period_start, period_end, no_b2b from imports.marketplace_summaries where {_BOUND} and marketplace = 'amazon'"
        " and no_b2b is not null and period_start is not null order by created_at desc, id desc")).all()
    newest = {m: next((r.no_b2b for r in rows if f"{r.period_start:%Y-%m}" <= m <= f"{r.period_end:%Y-%m}"), False) for m in months}
    return {m for m, none in newest.items() if none}
