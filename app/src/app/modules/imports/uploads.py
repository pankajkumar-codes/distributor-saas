"""Uploads (LLD-7 §2.1, §3; R1-M3): a file goes to the object store on a presigned POST,
`complete` checks it arrived, and the parse job reads it.

An upload belongs to a section (a platform, or the user's own invoices) and holds no cell
values. This slice stops before staging: a section with no registered reader rejects the
file with a plain message, and a PDF for the own-invoice section is stored and marked read
with no rows (reading it is R1-M6). Staging, held rows and the preview come next.

Every query filters `business_id` explicitly as well as relying on row-level security. The
caller runs inside a business unit of work, whose route has checked the permission.
"""

import hashlib
import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import text

from app.modules.refdata import value_on
from platform_common import audit, storage
from platform_common.clock import get_clock
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from . import doc_numbers, summaries
from .parsing import FileRejected
from .readers import SECTIONS
from .reading import Refused, note_dates, read_pdf, read_upload

MAX_FILE_NAME = 255
CONTENT_TYPES = {
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".zip": "application/zip",
    ".pdf": "application/pdf",
}
# Which extensions each section takes. Platform reports may come zipped (Amazon, Meesho);
# the own-invoice Excel sheet and the PDF invoices may not.
ALLOWED = {
    "amazon": (".csv", ".xlsx", ".zip", ".pdf"),  # a PDF only to say what it is (#905)
    "flipkart": (".csv", ".xlsx", ".zip", ".pdf"),  # a PDF only to say what it is (#905)
    "meesho": (".csv", ".xlsx", ".zip", ".pdf"),  # a PDF only to say what it is (#905)
    "own_invoices_excel": (".csv", ".xlsx"),
    "own_invoices_pdf": (".pdf",),
}
# Plain words for each way a file can be turned away, shown beside the upload.
REJECT_MESSAGES = {
    "no_reader": "We can't read this kind of report yet.",
    "not_a_pdf": "This file isn't a PDF.",
    "pdf_not_a_report": "This PDF isn't the marketplace's report or a bill made out to you. Upload the monthly report here"
                        " (CSV, Excel or zip). An invoice you issued goes under Your own sales invoices, and a supplier's"
                        " bill under Purchases.",
    "pdf_encrypted": "This PDF is password protected. Save an unprotected copy and upload it again.",
    "pdf_ambiguous": "We couldn't tell where one invoice ends and the next begins. Upload each invoice as its own PDF.",
    "pdf_too_big": "This PDF has more pages or invoices than we can read at once. Split it and upload the parts.",
    "pdf_too_complex": "This PDF is too complex for us to read here. Type the rows or upload the Excel.",
    "no_text_layer": "This looks like a scan or a photo, so we can't read it. Type the rows or upload the Excel.",
    "upload_changed": "The file in storage isn't the one you chose. Upload it again.",
    "read_failed": "We couldn't read this file. Try uploading it again, or contact support.",
    "unreadable_file": "We couldn't open this file. Save it as .xlsx or CSV (UTF-8) and upload it again.",
    "bad_zip": "This zip holds files this card doesn't read. It should hold only the platform's own report files. To add"
               " several reports at once, use A zip of your reports.",
    "unknown_layout": "We can't read this file's columns. Check it is the right report.",
    "needs_choice": "This file fits more than one kind of report. We'll ask you to choose soon; for now it can't be read.",
    "gstin_missing": "We couldn't find the seller's GSTIN in this file.",
    "wrong_gstin": "This file is for a different GSTIN than your business.",
    "not_allowed": "Whoever started this upload can no longer upload files.",
    # #853: files a marketplace gives you that are not your sales report, said in plain words.
    "bill_to_you": "This is a bill made out to your business (a purchase, or a marketplace's fee invoice), not one of your"
                   " sales. Its GST is input tax credit you can claim: add it to Purchases.",
    "marketplace_order_invoice": "This is a marketplace order invoice. If it is for one of your sales, that sale is already in"
                                 " the marketplace's sales report, so it isn't added here: adding it would count it twice."
                                 " If you bought this, add it under Purchases.",
    "gstr1_summary": "This is a GSTR-1 summary a marketplace made. Upload it on its own under that marketplace: Kartaa"
                     " compares it with your sales there. Your sales themselves come from the marketplace's sales report (for"
                     " Amazon, the MTR report).",
    "stock_transfer_report": "This is a stock transfer report: goods moved between your own GSTINs. Each transfer is a taxable"
                             " supply, so its invoice belongs in GSTR-1 as a sale to your other GSTIN (Table 4), with IGST."
                             " Kartaa can't read this file yet. Before you file, add each transfer invoice under Your own"
                             " sales invoices, with your other GSTIN as the buyer.",
    "fee_report": "This file lists the marketplace's fees and commission. Fees are a purchase from the marketplace, not your"
                  " sales, so they don't go into GSTR-1. Their GST shows in your GSTR-2B.",
    "order_invoices_list": "This lists the invoices the marketplace made for each order. Those sales are already in its sales"
                           " report, so you don't need this file.",
    "invoice_pdfs_zip": "This zip holds invoice PDFs, not a sales report. The marketplace's invoices for your orders are"
                        " already in its sales report, and its fee invoices show in your GSTR-2B. Upload the sales report.",
}
PDF_MAGIC = b"%PDF-"


@dataclass(frozen=True)
class Upload:
    id: uuid.UUID
    section: str
    s3_key: str
    file_name: str
    size_bytes: int
    status: str
    reject_reason: str | None
    checksum_sha256: str | None
    run_id: uuid.UUID | None
    raw_deleted_at: datetime | None
    created_at: datetime

    @property
    def reject_message(self) -> str | None:
        return None if self.reject_reason is None else REJECT_MESSAGES.get(self.reject_reason, "We couldn't read this file.")


_COLUMNS = ("id, section, s3_key, file_name, size_bytes, status, reject_reason, checksum_sha256, run_id,"
            " raw_deleted_at, created_at")


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


def content_type_for(file_name: str) -> str:
    dot = file_name.rfind(".")
    return CONTENT_TYPES[file_name[dot:].lower()]


def get(uow: UnitOfWork, upload_id: uuid.UUID, *, lock: bool = False) -> Upload:
    row = uow.tx.execute(
        text(f"select {_COLUMNS} from imports.uploads where id = :u and business_id = :b" + (" for update" if lock else "")),
        {"u": upload_id, "b": _business(uow)},
    ).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, or another business's upload
    return Upload(*row)


def month_range(frm: date | None, to: date | None) -> tuple[str, str] | None:
    """The `YYYY-MM` bounds of a from/to filter, or None when neither is given."""
    if frm is None and to is None:
        return None
    if frm is not None and to is not None and to < frm:
        raise Invalid("range_invalid", "The end date is before the start date.", field="to")
    return (frm.strftime("%Y-%m") if frm else "0000-01", to.strftime("%Y-%m") if to else "9999-12")


def in_range_sql(alias: str = "u") -> str:
    """An upload is in range when any month its live previews cover falls inside it. An upload with no
    month known (turned away, still reading, or a preview with no dated rows) is always listed: it can't
    be placed, and hiding it would hide a problem."""
    return (f" and (not exists (select 1 from imports.import_runs rr, jsonb_array_elements_text(rr.summary -> 'months') m"
            f"   where rr.upload_id = {alias}.id and rr.business_id = {alias}.business_id and rr.status <> 'discarded')"
            f" or exists (select 1 from imports.import_runs rr, jsonb_array_elements_text(rr.summary -> 'months') m"
            f"   where rr.upload_id = {alias}.id and rr.business_id = {alias}.business_id and rr.status <> 'discarded'"
            f"   and m between :fm and :tm))")


def list_uploads(uow: UnitOfWork, section: str | None, limit: int, offset: int,
                 months: tuple[str, str] | None = None) -> tuple[list[Upload], bool]:
    if section is not None and section not in SECTIONS:
        raise Invalid("unknown_section", "That isn't an upload section.", field="section")
    rows = uow.tx.execute(
        text(f"select {_COLUMNS} from imports.uploads u where business_id = :b and (cast(:s as text) is null or section = :s)"
             + (in_range_sql("u") if months else "")
             + " order by created_at desc, id desc limit :n offset :o"),
        {"b": _business(uow), "s": section, "n": limit + 1, "o": offset,
         **({"fm": months[0], "tm": months[1]} if months else {})},
    ).all()
    return [Upload(*r) for r in rows[:limit]], len(rows) > limit


def start(uow: UnitOfWork, section: str, file_name: str, size_bytes: int, today: date) -> Upload:
    """A `pending` upload and the exact key its file must be posted to."""
    if section not in SECTIONS:
        raise Invalid("unknown_section", "That isn't an upload section.", field="section")
    name = (file_name or "").strip()
    if not name or len(name) > MAX_FILE_NAME or not name.isprintable():
        raise Invalid("file_name_invalid", "Give the file's name", field="file_name")
    dot = name.rfind(".")
    ext = name[dot:].lower() if dot >= 0 else ""
    if ext not in ALLOWED[section]:
        wanted = ", ".join(ALLOWED[section])
        raise Invalid("file_type_not_allowed", f"This section takes {wanted} files", field="file_name")
    most = int(value_on(uow.tx, "imports.max_file_bytes", today))
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or not 0 < size_bytes <= most:
        raise Invalid("file_too_large", f"The file can be at most {most // (1024 * 1024)} MB", field="size_bytes")
    upload_id = uuid7()
    uow.tx.execute(
        text("insert into imports.uploads (id, business_id, section, s3_key, file_name, size_bytes, created_by)"
             " values (:i, :b, :s, :k, :n, :z, :me)"),
        {"i": upload_id, "b": _business(uow), "s": section, "k": storage.key_for(_business(uow), "uploads", upload_id),
         "n": name, "z": size_bytes, "me": uow.principal.user_id},
    )
    return get(uow, upload_id)


def received(uow: UnitOfWork, upload_id: uuid.UUID, today: date) -> Upload:
    """The complete route: the store is asked, never the client. Calling it again after the
    upload moved on returns it unchanged, so the route returns the same job."""
    up = get(uow, upload_id, lock=True)
    if up.status in ("rejected", "expired"):
        raise Conflict("upload_closed", "This upload was closed. Upload the file again")
    if up.status != "pending":
        return up
    info = storage.get_store().head(_business(uow), storage.check_key(_business(uow), up.s3_key))
    if info is None:
        raise Conflict("upload_not_received", "The file hasn't finished uploading. Upload it again")
    most = int(value_on(uow.tx, "imports.max_file_bytes", today))
    if not 0 < info.size <= most:
        raise Invalid("file_too_large", f"The file can be at most {most // (1024 * 1024)} MB", field="size_bytes")
    if info.size != up.size_bytes:
        raise Conflict("upload_size_mismatch", "The uploaded file isn't the one you chose. Upload it again")
    _set(uow, upload_id, status="received")
    audit.record(uow, "imports.upload_received", "upload", upload_id, data={"section": up.section, "upload_id": str(upload_id)})
    return get(uow, upload_id)


def _set(uow: UnitOfWork, upload_id: uuid.UUID, **cols) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    uow.tx.execute(
        text(f"update imports.uploads set {sets}, updated_at = now() where id = :u and business_id = :b"),
        {**cols, "u": upload_id, "b": _business(uow)},
    )


def reject(uow: UnitOfWork, upload_id: uuid.UUID, reason: str) -> None:
    section = get(uow, upload_id).section
    _set(uow, upload_id, status="rejected", reject_reason=reason)
    audit.record(uow, "imports.rejected", "upload", upload_id,
                 data={"section": section, "upload_id": str(upload_id), "reason": reason})


def read_object(uow: UnitOfWork, up: Upload) -> bytes:
    """For the parse job: the uploaded bytes, from this business's key only."""
    return storage.get_store().get_bytes(_business(uow), storage.check_key(_business(uow), up.s3_key))


def _keep_summary(uow: UnitOfWork, up: Upload, found: summaries.Found) -> str | None:
    """Stores a marketplace's own GSTR-1 summary (#910). Returns the reject code when it can't be used."""
    from app.modules.business.interface import business_card

    if found.marketplace != up.section:
        return "gstr1_summary"
    card = business_card(uow.tx, [uow.principal.business_id])
    try:
        summaries.store(uow, up.id, summaries.parse(found, (card[0].gstin if card else None) or ""))
    except summaries.OtherGstin:
        return "wrong_gstin"
    except FileRejected:
        return "unknown_layout"
    return None


def process(uow: UnitOfWork, upload_id: uuid.UUID) -> Upload:
    """The parse job's body. Moves a received upload to parsed (or stored, for a PDF), or rejected, in the job's
    transaction, so a crash leaves it received and the retry starts again."""
    from .readers import readers_for

    up = get(uow, upload_id, lock=True)
    if up.status in ("parsed", "stored", "rejected", "expired"):
        return up  # a redelivery
    content = read_object(uow, up)
    if len(content) != up.size_bytes:
        reject(uow, upload_id, "upload_changed")
        return get(uow, upload_id)
    sha = hashlib.sha256(content).hexdigest()
    _set(uow, upload_id, checksum_sha256=sha)
    if up.section == "own_invoices_pdf" and not content.startswith(PDF_MAGIC):
        reject(uow, upload_id, "not_a_pdf")
        return get(uow, upload_id)
    if up.section == "meesho" and (workbook := doc_numbers.find(up.file_name, content)) is not None:
        # #903: Meesho's list of the invoice and credit-note numbers it issued (Tax_invoice_details, on its own or in the
        # TAX_INVOICE zip). Kept for Table 13 only; it is never a sale, so the upload makes no run.
        try:
            parsed = doc_numbers.parse(workbook)
            dates = note_dates(uow, doc_numbers.note_pdfs(up.file_name, content, parsed), get_clock().today())
            doc_numbers.store(uow, upload_id, doc_numbers.with_note_dates(parsed, dates))
        except FileRejected:
            reject(uow, upload_id, "unknown_layout")
            return get(uow, upload_id)
        _set(uow, upload_id, status="parsed")
        return get(uow, upload_id)
    if up.section in summaries.SECTIONS and (found := summaries.find(up.file_name, content)) is not None:
        # #910: the marketplace's own GSTR-1 summary. Compared with the sales on the return, never added to them: no run.
        code = _keep_summary(uow, up, found)
        if code:
            reject(uow, upload_id, code)
        else:
            _set(uow, upload_id, status="parsed")
        return get(uow, upload_id)
    if not readers_for(up.section):
        reject(uow, upload_id, "no_reader")
        return get(uow, upload_id)
    try:
        if up.section == "own_invoices_pdf":
            runs = read_pdf(uow, upload_id=upload_id, file_name=up.file_name, content=content, today=get_clock().today())
        else:
            runs = read_upload(uow, upload_id=upload_id, section=up.section, file_name=up.file_name, content=content,
                               today=get_clock().today())
    except Refused as refused:
        reject(uow, upload_id, refused.code)
        return get(uow, upload_id)
    _set(uow, upload_id, status="parsed", run_id=runs[0].id)  # a zip may hold several runs; the first is linked
    return get(uow, upload_id)
