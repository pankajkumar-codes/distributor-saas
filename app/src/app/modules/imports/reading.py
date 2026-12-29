"""The parse job's reading step (LLD-7 §3, R1-M3): from an uploaded file's bytes to staged runs.

Unpacks a zip (guarded), reads each file into a table, finds the one reader of the section
that recognises it, checks the file is the business's own (seller GSTIN), and stages it
through `staging.stage`, which applies the reader's hold rule. A file that cannot be used
raises `Refused` with a code the upload keeps as its reject reason; nothing is staged for
it. Staging runs in the caller's transaction, so a crash leaves no half run.

Cell values never reach a log or an audit row from here; only ids and counts do.
"""

import dataclasses
import io
import logging
import zipfile
import uuid

from app.modules.business.interface import business_card, gstin_pan
from app.modules.catalog.interface import special_buyer_gstins
from app.modules.refdata import first_valid_from, value_on
from platform_common.uow import UnitOfWork

from . import staging
from .side_files import recognise
from .summaries import months_in
from .states import codes_by_text
from .pdf import Limits, PdfRefused, to_table
from .pdf.derive import derive
from .pdf.sandbox import read_note_dates, read_sandboxed
from .models import ImportRun, StagedRowStatus
from .parsing import FileRejected, open_zip, parse, read_table, sheet_names
from .readers import HOLD_REASONS, PLATFORM_SECTIONS, Reader, readers_for
from .readers.base import MIXED_GSTINS

log = logging.getLogger(__name__)


class Refused(Exception):
    """The file can't be used. `code` is the upload's reject reason."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


def read_upload(uow: UnitOfWork, *, upload_id: uuid.UUID, section: str, file_name: str, content: bytes,
                today) -> list[ImportRun]:
    """Stages every file in the upload and returns its runs in file order."""
    if file_name.lower().endswith(".pdf"):
        # A marketplace card takes a PDF only to say what it is: a fee invoice is a bill to add to Purchases (#905).
        raise Refused(_marketplace_pdf(uow, content, today))
    readers = readers_for(section)
    try:
        files = _files(uow, file_name, content, readers, today)
        tables = [table for name, data in files for table in file_tables(name, data, readers)]
        return stage_tables(uow, upload_id=upload_id, readers=readers, tables=tables, today=today,
                            file_name=file_name)
    except Refused as refused:
        # A file the card can't read may be one a marketplace gives beside its sales report: say what it is (#853).
        if refused.code in ("unknown_layout", "unreadable_file", "bad_zip") and (code := recognise(file_name, content)):
            if code == "invoice_pdfs_zip" and (bill := _zipped_bill(uow, content, today)):
                raise Refused(bill) from None  # one fee invoice, zipped (Meesho, #905)
            raise Refused(code) from None
        raise


def _zipped_bill(uow: UnitOfWork, content: bytes, today) -> str | None:
    """Which bill made out to the business a zip holding exactly one PDF is (#905), or None."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            items = [i for i in z.infolist() if not i.is_dir()]
            if len(items) != 1 or not items[0].filename.lower().endswith(".pdf"):
                return None
            if items[0].file_size > int(value_on(uow.tx, "imports.max_file_bytes", today)):
                return None
            pdf = z.read(items[0])
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    code = _kind_of_pdf(uow, pdf, today)
    return code if code in BILLS else None


def _marketplace_pdf(uow: UnitOfWork, content: bytes, today) -> str:
    """What a PDF dropped on a marketplace's card is (#905): a bill made out to the business, a marketplace's order
    invoice, or neither, said as the refusal's code. Nothing from it is staged."""
    from .uploads import PDF_MAGIC

    if not content.startswith(PDF_MAGIC):
        return "not_a_pdf"
    return _kind_of_pdf(uow, content, today) or "pdf_not_a_report"


def _kind_of_pdf(uow: UnitOfWork, pdf: bytes, today) -> str | None:
    tx = uow.tx
    card = business_card(tx, [uow.principal.business_id])
    memory = int(value_on(tx, "imports.pdf.max_memory_mb", today)) * MB
    hsn = value_on(tx, "hsn.pattern", today).pattern
    return _bill_kind(pdf, pdf_limits(tx, today), hsn, memory, card[0].gstin if card else None,
                      _fee_pans(uow, today))


# What a refused PDF is called on the upload, never what the file held. A file that ran out of time or memory fails the
# same way every time, so it says so (`pdf_too_complex`); anything else unreadable is `read_failed`.
PDF_REJECTS = {"not_a_pdf": "not_a_pdf", "encrypted": "pdf_encrypted", "ambiguous_split": "pdf_ambiguous",
               "too_many_pages": "pdf_too_big", "too_many_documents": "pdf_too_big", "too_slow": "pdf_too_complex",
               "too_complex": "pdf_too_complex"}
MB = 1024 * 1024


def pdf_limits(tx, today) -> Limits:
    """The caps on an untrusted PDF, all from refdata."""
    return Limits(max_pages=int(value_on(tx, "imports.pdf.max_pages", today)),
                  max_chars_per_page=int(value_on(tx, "imports.pdf.max_chars_per_page", today)),
                  max_documents=int(value_on(tx, "imports.pdf.max_documents", today)),
                  max_seconds=int(value_on(tx, "imports.pdf.max_seconds", today)))


def read_pdf(uow: UnitOfWork, *, upload_id: uuid.UUID, file_name: str, content: bytes, today) -> list[ImportRun]:
    """Reads an own-invoice PDF in the sandbox and stages its invoices like a spreadsheet's rows. A PDF with a page that
    has no text layer (a scan or a photo) is refused whole: a page with no text has no row to hold, and OCR is a later
    slice."""
    tx = uow.tx
    limits = pdf_limits(tx, today)
    hsn = value_on(tx, "hsn.pattern", today).pattern
    memory = int(value_on(tx, "imports.pdf.max_memory_mb", today)) * MB
    card = business_card(tx, [uow.principal.business_id])
    own_gstin = card[0].gstin if card else None
    pans = _fee_pans(uow, today)
    try:
        result = read_sandboxed(content, limits, hsn, max_memory_bytes=memory)
    except PdfRefused as refused:
        if refused.code == "ambiguous_split":  # a fee bill's page 2 repeats the title (#853): say what the file is
            if code := _bill_kind(content, limits, hsn, memory, own_gstin, pans):
                raise Refused(code) from None
        raise Refused(PDF_REJECTS.get(refused.code, "read_failed")) from None
    if result.unreadable_pages or not result.invoices:
        raise Refused("no_text_layer")
    if code := not_a_sale(result.invoices, own_gstin, pans):
        raise Refused(code)
    if all(_no_gst_on(inv) for inv in result.invoices):
        raise Refused("non_gst_invoice")
    invoices = tuple(derive(inv) for inv in result.invoices)  # a per-half rate and an unprinted intra-state place (#852)
    table = to_table(invoices, filename=file_name, pdf=content)
    return stage_tables(uow, upload_id=upload_id, readers=readers_for("own_invoices_pdf"), tables=[table],
                        today=today)


def note_dates(uow: UnitOfWork, pdfs: list[bytes], today) -> dict:
    """The date printed on each of these credit-note PDFs, by note number, read in the sandbox (#907)."""
    if not pdfs:
        return {}
    memory = int(value_on(uow.tx, "imports.pdf.max_memory_mb", today)) * MB
    return read_note_dates(pdfs, pdf_limits(uow.tx, today), max_memory_bytes=memory)


def _bill_kind(content: bytes, limits: Limits, hsn: str, memory: int, own_gstin: str | None,
               pans: frozenset[str]) -> str | None:
    """Why a PDF the own-invoice reader could not split is not a sale, if it is a bill: read again as a supplier's bill
    (a page that only repeats the title continues it, #851). Only the refusal's code comes from this read; nothing from
    it is staged, and own sales keep the strict split."""
    try:
        bill = read_sandboxed(content, limits, hsn, max_memory_bytes=memory, supplier_bill=True)
    except PdfRefused:
        return None
    return not_a_sale(bill.invoices, own_gstin, pans) if bill.invoices and not bill.unreadable_pages else None


def _no_gst_on(inv) -> bool:
    """An invoice that prints no GSTIN at all and no tax or rate: one made without GST (#949). It was always refused, for
    want of the seller's GSTIN; this only says why in the seller's words."""
    return not (inv.gstins or inv.seller_gstin or inv.buyer_gstin or any(
        (v or "").strip(" 0.") for ln in inv.lines for v in (ln.gst_rate, ln.igst, ln.cgst, ln.sgst)))


BILLS = ("bill_to_you", "bill_marketplace_fee")


def _fee_pans(uow: UnitOfWork, today) -> frozenset[str]:
    from .purchases import fee_pans

    return fee_pans(uow.tx, today)


def not_a_sale(invoices, own_gstin: str | None, pans: frozenset[str] = frozenset()) -> str | None:
    """Why a PDF of invoices is not the seller's own sales (#853), or None. A bill made out to the business by someone
    else (a purchase, or a marketplace's fee invoice) is `bill_to_you`; an invoice the marketplace made for an order the
    seller sold through it is `marketplace_order_invoice`, already in that marketplace's report, so reading it here would
    count the sale twice. Anything else goes on to the usual checks. A bill whose every page is from a marketplace on the
    fee list (`pans`) is `bill_marketplace_fee` (D-226), so it can go to its own section without a question."""
    from .purchases import is_marketplace_fee

    own = (own_gstin or "").strip().upper()
    for inv in invoices:
        seller, buyer = (inv.seller_gstin or "").upper(), (inv.buyer_gstin or "").upper()
        printed = [g.upper() for g in (inv.gstins or "").split(",") if g]
        billed = {g.upper() for g in (inv.buyer_gstins or "").split(",") if g}
        if own and seller != own and (buyer == own or own in billed or (printed and printed[0] != own and own in printed)):
            fees = all(is_marketplace_fee(i.seller_gstin or (i.gstins or "").split(",")[0], pans) for i in invoices)
            return "bill_marketplace_fee" if fees else "bill_to_you"  # made out to the business, or the business's GSTIN printed after another's letterhead
    if any(inv.kind_hint == "marketplace_order" for inv in invoices):
        return "marketplace_order_invoice"
    return None


def stage_tables(uow: UnitOfWork, *, upload_id: uuid.UUID, readers: list[Reader], tables: list,
                 today, file_name: str = "") -> list[ImportRun]:
    """Checks each table against the section's readers and the business's own GSTIN, then stages them. Shared by
    the files read from a spreadsheet and the table made from a PDF's extraction (R1-M6)."""
    business_id = uow.principal.business_id
    card = business_card(uow.tx, [business_id])
    own_gstin = card[0].gstin if card else None

    parsed = []
    for table in tables:
        matches = reader_matches(readers, table)
        if not matches:
            raise Refused("unknown_layout")
        if len(matches) > 1:
            raise Refused("needs_choice")  # the choose endpoint arrives with a second reader of one layout
        reader = matches[0]
        # Every file is checked before any is staged, so a refusal never leaves a run behind.
        file_gstin = reader.gstin(table)
        if not file_gstin:
            has_rows = getattr(reader, "has_rows", None)
            if has_rows is not None and not has_rows(table):
                parsed.append((table, reader, {}))  # a header and no rows: an empty run, nothing to check
                continue
            raise Refused("gstin_missing")
        others: dict[str, int] = {}
        if file_gstin == MIXED_GSTINS and own_gstin is not None and hasattr(reader, "keep_gstin"):
            table, others = _own_rows_only(reader, table, own_gstin)
            file_gstin = own_gstin if others else file_gstin
        if own_gstin is None or file_gstin.strip().upper() != own_gstin:
            raise Refused("wrong_gstin")
        parsed.append((table, reader, others))

    # Parse every table first, so a sheet with no rows (a month with no cash-back) can take the months of the
    # other sheets of its file when its run is inserted: the app role cannot update a run afterwards.
    profiles = [_profile(uow, reader, today) for _, reader, _ in parsed]
    results = [parse(table, profile) for (table, _, _), profile in zip(parsed, profiles, strict=True)]
    own = [_months(profile.marketplace, getattr(reader, "coverage_field", None), res, table.filename, file_name)
           for res, profile, (table, reader, _) in zip(results, profiles, parsed, strict=True)]
    shared = sorted({m for months in own for m in months})

    special = special_buyer_gstins(uow.tx)  # #868: SEZ and deemed-export buyers, held whatever the reader says
    runs: list[ImportRun] = []
    for (table, reader, others), profile, result, months in zip(parsed, profiles, results, own, strict=True):
        run, created = staging.stage(
            uow.tx,
            business_id=business_id,
            user_id=uow.principal.user_id,
            table=table,
            profile=profile,
            upload_id=upload_id,
            gstin=own_gstin,
            classify=_classifier(reader, _context(uow, reader, today), special),
            flag_live_overlap=True,
            result=result,
            months=months or shared,
            other_gstins=others,
        )
        log.info("upload %s staged run %s (created=%s)", upload_id, run.id, created)
        runs.append(run)
    return runs


def _months(marketplace: str, field: str | None, result, *names: str) -> list[str]:
    """The months a file covers. A marketplace names its month in the file's name, which holds for a month with no rows
    and isn't moved by an order placed in the month before. A name that shares no month with the rows' own dates is not
    believed, and a file of the business's own can be called anything."""
    dated = staging.coverage_months(result, field)
    named = months_in(*names) if marketplace in PLATFORM_SECTIONS else []
    return named if named and (not dated or set(named) & set(dated)) else dated


def _own_rows_only(reader, table, own_gstin: str):
    """#875: a marketplace report lists every GSTIN of the seller's account, so a seller registered in two states gets
    one file for both. Only when this business's GSTIN is in it and every other GSTIN has this business's PAN (the same
    business, another state) are this business's rows kept and the others blanked and counted; any other mix is still
    refused whole as wrong_gstin. Returns the table and the other GSTINs' row counts, or the table unchanged and {}."""
    _, every = reader.keep_gstin(table, "")  # no GSTIN is "", so this counts the rows of each one
    if own_gstin not in every or any(gstin_pan(g) != gstin_pan(own_gstin) for g in every):
        return table, {}
    return reader.keep_gstin(table, own_gstin)


def _same_sheet(a: str | None, b: str | None) -> bool:
    return a is not None and b is not None and a.strip().lower() == b.strip().lower()


def _sheet_ok(reader: Reader, table) -> bool:
    wanted = getattr(reader, "sheet", None)
    # `any_sheet`: the reader's sheet name picks its sheet out of a workbook with several, but a CSV or a
    # workbook with one (renamed) sheet is still its file if the headers match.
    return wanted is None or _same_sheet(wanted, table.sheet) or bool(getattr(reader, "any_sheet", False))


def reader_matches(readers: list[Reader], table) -> list[Reader]:
    return [r for r in readers if _sheet_ok(r, table) and r.detect(table)]


def file_tables(name: str, data: bytes, readers: list[Reader]) -> list:
    """The tables to read from one file. A workbook with several sheets is read sheet by sheet: each
    sheet a reader of the section names becomes a table; other sheets (a Help sheet) are not read.
    A workbook none of whose sheets any reader names is read as before, which refuses it if it
    has several."""
    try:
        if name.lower().endswith(".xlsx"):
            wanted = [s for s in sheet_names(data) if any(_same_sheet(getattr(r, "sheet", None), s) for r in readers)]
            if wanted:
                tables = [read_table(data, name, sheet=s) for s in wanted]
                return [t for t in tables if t.rows] or tables  # a sheet with nothing at all is not a layout
        return [read_table(data, name)]
    except FileRejected:
        raise Refused("unreadable_file") from None


def _files(uow, file_name, content, readers: list[Reader], today) -> list[tuple[str, bytes]]:
    if not file_name.lower().endswith(".zip"):
        return [(file_name, content)]
    try:
        return open_zip(
            content,
            accepts=lambda name: any(r.accepts(name) for r in readers),
            max_entries=int(value_on(uow.tx, "imports.zip.max_entries", today)),
            max_inflate_bytes=int(value_on(uow.tx, "imports.zip.max_inflate_bytes", today)),
        )
    except FileRejected:
        raise Refused("bad_zip") from None


def _profile(uow, reader: Reader, today):
    """The reader's profile, usable as verified only when refdata also says so (LLD-7 L7-13).
    A reader with no refdata row counts as not verified."""
    profile = reader.profile()
    key = f"imports.profile.{reader.id}.verified"
    flag = bool(value_on(uow.tx, key, today)) if first_valid_from(uow.tx, key) is not None else False
    return dataclasses.replace(profile, verified=profile.verified and flag)


def _context(uow, reader: Reader, today) -> dict | None:
    """What a reader that names `refdata_keys` is given to decide a hold: the state list (codes and names,
    case-folded), the same text mapped to its state code, and each key's value on `today`. None for a reader that needs nothing."""
    keys = getattr(reader, "refdata_keys", None)
    if keys is None:
        return None
    by_text = codes_by_text(uow, today)
    return {"states": set(by_text), "state_codes": by_text, **{key: value_on(uow.tx, key, today) for key in keys}}


def _classifier(reader: Reader, context: dict | None = None, special: frozenset[str] = frozenset()):
    """`special`: the GSTINs of customers marked as SEZ or deemed-export buyers (#868). A sale to one is held as
    `sez_buyer` before any other reason, since no fix in Kartaa makes it fileable: it belongs in GSTR-1 Table 6B or 6C,
    which Kartaa does not build yet."""
    def classify(parsed):
        verdict = reader.classify(parsed) if context is None else reader.classify(parsed, context)
        buyer = str((parsed.normalized or {}).get("buyer_gstin") or "").strip().upper()
        if buyer and buyer in special and (verdict is None or verdict[0] != StagedRowStatus.skipped_zero):
            return StagedRowStatus.held, "sez_buyer"
        if verdict is None:
            return None
        status, reason = verdict
        if status == StagedRowStatus.held and reason not in HOLD_REASONS:
            raise ValueError(f"reader {reader.id!r} chose a hold reason it may not: {reason!r}")
        if status == StagedRowStatus.skipped_zero:
            return status, None
        if status != StagedRowStatus.held:
            raise ValueError(f"reader {reader.id!r} may only hold or skip a row, not {status!r}")
        return status, reason

    return classify


__all__ = ["Refused", "file_tables", "read_upload", "reader_matches"]