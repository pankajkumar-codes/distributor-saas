"""Meesho's invoice and credit-note numbers (#903), read from its Tax_invoice_details workbook.

Meesho's sales report (tcs_sales, tcs_sales_return) gives one row per sub-order and no invoice number, so the sub-order
stands in as the document number of a Meesho line (marketplace_documents.py, M-6/M-7). Meesho also gives a workbook,
`Tax_invoice_details.xlsx` (sheet `Invoice_Info`), inside its monthly TAX_INVOICE zip beside the invoice PDFs, or on its
own. It lists each document Meesho issued in the seller's name: Type (INVOICE or CREDIT NOTE), Order Date, Suborder No.,
Product Description, HSN, Invoice No. Kartaa keeps the Type, sub-order, number and order date of each row, so Table 13
(documents issued) can suggest Meesho's series from the numbers of the return's own Meesho sales and returns.

This list is never a sale: the sales come from the sales report only, so nothing is counted twice. Every row is kept with
its upload and sheet row; the published view lists each number once, so the same file again changes nothing. A row with a number Table 13 can't hold (more than 16 letters, digits, - or /) or with no sub-order is
left out and counted. Two numbers for one sub-order and kind are both kept; the reader of the list names that sub-order
and doesn't choose (CLAUDE.md rule 10).

Pure functions first (`find`, `parse`), then the store (`store`, `counts`). Cell values never reach a log or audit row.
"""

import io
import re
import uuid
import zipfile
from dataclasses import dataclass, replace
from datetime import date, datetime

from sqlalchemy import text

from platform_common import audit
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from .parsing import FileRejected, read_table, sheet_names

SHEET = "invoice_info"
WORKBOOK = re.compile(r"(^|/)tax_invoice_details\.xlsx$", re.I)
HEADERS = {"type": "type", "order date": "order_date", "suborder no.": "sub_order", "invoice no.": "doc_number"}
# CREDIT_DISCOUNT rows (numbered in their own CM series) are credit notes for a price cut, not tied to a return: kept as
# their own kind, so Table 13 never mixes them into the C series. Whether they count there is still being settled.
KINDS = {"invoice": "invoice", "credit note": "credit_note", "debit note": "debit_note",
         "credit_discount": "credit_discount", "credit discount": "credit_discount"}
NUMBER = re.compile(r"^[A-Za-z0-9/-]{1,16}$")
MAX_ENTRIES = 2000  # a month's TAX_INVOICE zip holds one PDF per document plus the workbook
MAX_INFLATE = 200 * 1024 * 1024
MAX_NOTE_PDFS, MAX_NOTE_BYTES = 200, 1024 * 1024  # price-cut notes read for their date; one PDF is about 2 KB


@dataclass(frozen=True)
class DocNumber:
    row_number: int
    doc_kind: str
    sub_order: str
    doc_number: str
    order_date: date | None
    note_date: date | None = None  # a price-cut note's own date, from its PDF in the same zip (#907)


@dataclass(frozen=True)
class Parsed:
    numbers: list[DocNumber]
    left_out: int  # rows with no usable kind, sub-order or number


def _is_list(data: bytes) -> bool:
    try:
        return SHEET in {s.strip().casefold() for s in sheet_names(data)}
    except (FileRejected, Exception):  # noqa: BLE001 - anything unreadable is just not this workbook
        return False


def find(file_name: str, data: bytes) -> bytes | None:
    """The bytes of Meesho's Tax_invoice_details workbook if the upload is one, or a zip holding one; otherwise None."""
    low = file_name.lower()
    if low.endswith(".xlsx"):
        return data if _is_list(data) else None
    if not low.endswith(".zip"):
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            infos = [i for i in z.infolist() if not i.is_dir()]
            if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_INFLATE:
                return None
            hits = [i for i in infos if WORKBOOK.search(i.filename)]
            if len(hits) != 1:
                return None
            inner = z.read(hits[0])
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError):
        return None
    return inner if _is_list(inner) else None


def other_reports(file_name: str, data: bytes) -> bool:
    """A zip with a spreadsheet or another zip in it beside the list."""
    if not file_name.lower().endswith(".zip"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            return any(n.lower().endswith((".csv", ".xlsx", ".zip")) and not WORKBOOK.search(n) for n in z.namelist())
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError):
        return False


def _day(value: str) -> date | None:
    head = (value or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(head, fmt).date()
        except ValueError:
            continue
    return None


def parse(workbook: bytes) -> Parsed:
    """The documents the workbook lists. Raises FileRejected when the sheet's header isn't Meesho's."""
    names = {s.strip().casefold(): s for s in sheet_names(workbook)}
    table = read_table(workbook, "Tax_invoice_details.xlsx", sheet=names[SHEET])
    if not table.rows:
        raise FileRejected("the sheet is empty")
    head = [c.strip().casefold() for c in table.rows[0]]
    cols = {key: head.index(h) for h, key in HEADERS.items() if h in head}
    if len(cols) != len(HEADERS):
        raise FileRejected("the sheet's columns aren't Meesho's invoice list")
    out, left = [], 0
    for n, row in enumerate(table.rows[1:], 2):
        cell = lambda k: (row[cols[k]] if cols[k] < len(row) else "").strip()  # noqa: E731
        if not any(c.strip() for c in row):
            continue
        kind, sub, number = KINDS.get(cell("type").casefold()), cell("sub_order"), cell("doc_number")
        if kind is None or not sub or len(sub) > 40 or not NUMBER.match(number):
            left += 1
            continue
        out.append(DocNumber(n, kind, sub, number, _day(cell("order_date"))))
    return Parsed(out, left)


def note_pdfs(file_name: str, data: bytes, parsed: Parsed) -> list[bytes]:
    """The PDFs of the price-cut notes the list names, from the same zip (each is named by its number). At most
    MAX_NOTE_PDFS of them: the rest are dated by their month."""
    wanted = _note_names(parsed)
    if not wanted or not file_name.lower().endswith(".zip"):
        return []
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            hits = [i for i in z.infolist() if i.filename.rsplit("/", 1)[-1].casefold() in wanted
                    and i.file_size <= MAX_NOTE_BYTES]
            return [z.read(i) for i in hits[:MAX_NOTE_PDFS]]
    except (zipfile.BadZipFile, ValueError, OSError, RuntimeError):
        return []


def _note_names(parsed: Parsed) -> set[str]:
    return {f"{d.doc_number}.pdf".casefold() for d in parsed.numbers if d.doc_kind == "credit_discount"}


def note_pdfs_among(files: list[tuple[str, bytes]], parsed: Parsed) -> list[bytes]:
    """The same, from files already taken out of their zip (#936)."""
    wanted = _note_names(parsed)
    return [data for name, data in files if name.casefold() in wanted and len(data) <= MAX_NOTE_BYTES][:MAX_NOTE_PDFS]


def with_note_dates(parsed: Parsed, dates: dict[str, date]) -> Parsed:
    """The list with each price-cut note's printed date."""
    return replace(parsed, numbers=[replace(d, note_date=dates.get(d.doc_number)) if d.doc_kind == "credit_discount" else d
                                    for d in parsed.numbers])


def price_cut_dates(uow: UnitOfWork, sub_orders: set[str]) -> dict[str, date]:
    """The date printed on each sub-order's price-cut note, where the lists uploaded so far agree on one."""
    if not sub_orders:
        return {}
    rows = uow.tx.execute(
        text("select sub_order, min(note_date) as day from imports.marketplace_doc_numbers where business_id = :b"
             " and marketplace = 'meesho' and doc_kind = 'credit_discount' and sub_order = any(:s) and note_date is not null"
             " group by sub_order having count(distinct note_date) = 1"),
        {"b": uow.principal.business_id, "s": sorted(sub_orders)}).all()
    return {r.sub_order: r.day for r in rows}


def store(uow: UnitOfWork, upload_id: uuid.UUID, parsed: Parsed, marketplace: str = "meesho") -> int:
    """Keeps every number of an upload with its sheet row (a redelivered job adds nothing). Returns how many it listed."""
    b = uow.principal.business_id
    if parsed.numbers:
        uow.tx.execute(
            text("insert into imports.marketplace_doc_numbers (id, business_id, upload_id, row_number, marketplace,"
                 " doc_kind, sub_order, doc_number, order_date, note_date)"
                 " values (:i, :b, :u, :r, :m, :k, :s, :n, :d, :nd)"
                 " on conflict (upload_id, row_number) do nothing"),
            [{"i": uuid7(), "b": b, "u": upload_id, "r": d.row_number, "m": marketplace, "k": d.doc_kind,
              "s": d.sub_order, "n": d.doc_number, "d": d.order_date,
              "nd": d.note_date} for d in parsed.numbers],
        )  # fmt: skip
    audit.record(uow, "imports.doc_numbers_read", "upload", upload_id,
                 data={"marketplace": marketplace, "listed": len(parsed.numbers), "left_out": parsed.left_out})
    return len(parsed.numbers)


def counts(uow: UnitOfWork, upload_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many document numbers each upload listed."""
    if not upload_ids:
        return {}
    rows = uow.tx.execute(
        text("select upload_id, count(*) from imports.marketplace_doc_numbers where business_id = :b"
             " and upload_id = any(:ids) group by upload_id"),
        {"b": uow.principal.business_id, "ids": list(upload_ids)},
    ).all()
    return {r[0]: int(r[1]) for r in rows}
