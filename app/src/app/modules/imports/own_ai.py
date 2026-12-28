"""The seller's own sales invoices made outside Kartaa, read by AI and confirmed one by one (#732).

A business uploads a photo, a scan or a PDF of invoices it issued outside Kartaa (Tally, a bill book, Excel). When
refdata `imports.own_invoices.ai_reader_enabled` is on and a reader is configured for this environment, the parse job
sends the file to the AI reader (Claude on Bedrock, India-only profile, D-094, D-134) and stores one draft per invoice
it found, exactly as read. Otherwise, or when the reader fails, refuses or a spend cap is reached, a PDF with a text
layer gets one draft per invoice filled from that text, as the upload card reads it (`TEXT_READER`, #867), so a value
the PDF does not print (a quantity) is typed in and nothing else is retyped; any other file gets one blank draft with a
plain reason, to be typed in against the stored file.

Nothing read reaches a return by itself. The seller opens each draft, corrects it, and confirms it. `check` runs on the
values the seller sends (never on the AI's), and `confirm` runs it again: a block refuses the confirm, a difference in
the amounts needs the seller's explicit "the invoice really shows these amounts". The confirmed values are then written
as a one-invoice table in the Excel template's columns, staged with `readers.own_ai.OwnAiReader` and confirmed through
the existing upload confirm (`confirm.confirm`) in the same transaction, so the hold rules, the period lock, the
return assignment and the documents are exactly the Excel template's. Any refusal there rolls everything back.

Drafts and reviews are insert-only. A value read or typed never reaches a log or an audit row; only ids, counts,
codes and field names do.
"""

import hashlib
import json
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from sqlalchemy import text

from app.modules.business.interface import business_card, check_gstin, fy_of, hsn_min_digits, marketplace_default_unit
from app.modules.refdata import state_codes, value_on
from platform_common import audit, storage
from platform_common.clock import Clock, get_clock
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

from . import confirm as run_confirm
from . import documents
from .bill_reader import get_bill_reader, media_of
from .parsing import SourceTable
from .pdf import PdfRefused
from .pdf.derive import derive
from .pdf.sandbox import read_sandboxed
from .purchases import HEIC_BRAND_AT, PDF_MAGIC, _ai_day_start, reserve_daily_ai_read
from .reading import MB, PDF_REJECTS, Refused, pdf_limits, stage_tables
from .readers.own_ai import SHEET, OwnAiReader
from .readers.own_excel import COLUMNS, NUMBER_PATTERN_KEY

MAX_FILE_NAME = 255
MAX_LINES = 300
SECTION = "own_invoices_pdf"  # the AI file is a picture or PDF of the seller's own invoices (see readers/own_ai.py)
EXTENSIONS = {
    ".pdf": ("pdf", "application/pdf"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
    ".heic": ("image", "image/heic"),
}
REJECT_MESSAGES = {
    "not_a_pdf": "This file isn't a PDF.",
    "not_an_image": "This file isn't a photo we can read. Use a JPG or PNG picture.",
    "already_uploaded": "You have already uploaded this exact file.",
    "pdf_encrypted": "This PDF is password protected. Save an unprotected copy and upload it again.",
    "pdf_ambiguous": "We couldn't tell where one invoice ends and the next begins. Upload each invoice on its own.",
    "pdf_too_big": "This PDF has more pages than we can read at once. Split it and upload the parts.",
    "pdf_too_complex": "This PDF is too complex for us to read. Upload it as a photo.",
    "upload_changed": "The file in storage isn't the one you chose. Upload it again.",
    "read_failed": "We couldn't read this file. Try uploading it again, or contact support.",
    "not_allowed": "Whoever started this upload can no longer upload files.",
}
# Why a file was not read by AI: shown on its blank draft. Fixed codes, never a value.
SKIP_MESSAGES = {
    "reader_off": "AI reading is switched off. Type the invoice in from the file.",
    "file_kind_not_read": "AI can't read this kind of picture (HEIC). Type the invoice in, or upload a JPG or PNG.",
    "too_many_pages": "This file has too many pages for AI reading. Type the invoice in, or split the file.",
    "monthly_reads_used": "This month's AI reading limit for your business is used up. Type the invoice in.",
    "daily_reads_used": "Your AI reading limit for today is used up. Type the invoice in, or try again tomorrow.",
    "platform_reads_used": "Kartaa's AI reading limit for today is used up. Type the invoice in, or try again tomorrow.",
    "nothing_read": "AI found no invoice in this file. Type it in from the file.",
}
# A PDF with a text layer that AI did not read: its drafts are filled from that text (#867), as the upload card reads it.
TEXT_READER = "pdf_text_v1"
_FAILED = "AI couldn't read this file. Type the invoice in from the file."
DOC_TYPES = {"Invoice": "invoice", "Credit note": "credit_note", "Debit note": "debit_note"}
DOC_FIELDS = ("seller_gstin", "doc_number", "doc_date", "original_number", "buyer_gstin", "place_of_supply",
              "invoice_total")
LINE_FIELDS = ("description", "hsn", "quantity", "unit", "taxable_value", "gst_rate", "igst", "cgst", "sgst", "cess")
PAISA = Decimal("0.01")
_AMOUNT = re.compile(r"^-?[0-9]{1,15}(\.[0-9]{1,4})?$")


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


# ---------------------------------------------------------------------------------------------------------- files


@dataclass(frozen=True)
class AiFile:
    id: uuid.UUID
    file_name: str
    size_bytes: int
    kind: str
    status: str
    reject_reason: str | None
    s3_key: str
    created_at: datetime

    @property
    def reject_message(self) -> str | None:
        return None if self.reject_reason is None else REJECT_MESSAGES.get(self.reject_reason, "We couldn't read this file.")


_FILE_COLUMNS = "id, file_name, size_bytes, kind, status, reject_reason, s3_key, created_at"


def enabled(uow: UnitOfWork, today: date) -> bool:
    """The switch, or the local demo's practice reader (free, debug only), which needs none."""
    reader = get_bill_reader()
    return bool(getattr(reader, "practice", False) or value_on(uow.tx, "imports.own_invoices.ai_reader_enabled", today))


def get_file(uow: UnitOfWork, file_id: uuid.UUID, *, lock: bool = False) -> AiFile:
    row = uow.tx.execute(
        text(f"select {_FILE_COLUMNS} from imports.own_ai_files where id = :f and business_id = :b"
             + (" for update" if lock else "")), {"f": file_id, "b": _business(uow)}).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, or another business's file
    return AiFile(*row)


def list_files(uow: UnitOfWork, limit: int, offset: int) -> tuple[list[AiFile], bool]:
    rows = uow.tx.execute(
        text(f"select {_FILE_COLUMNS} from imports.own_ai_files where business_id = :b"
             " order by created_at desc, id desc limit :n offset :o"),
        {"b": _business(uow), "n": limit + 1, "o": offset}).all()
    return [AiFile(*r) for r in rows[:limit]], len(rows) > limit


def content_type_for(file_name: str) -> str:
    return EXTENSIONS[file_name[file_name.rfind("."):].lower()][1]


def start(uow: UnitOfWork, file_name: str, size_bytes: int, today: date) -> AiFile:
    """A `pending` file and the exact key it must be posted to. Refused while AI reading is off, so nobody uploads a
    file that would never be read."""
    if not enabled(uow, today):
        raise Conflict("ai_reader_off", "AI reading of your own invoices isn't switched on yet.")
    name = (file_name or "").strip()
    if not name or len(name) > MAX_FILE_NAME or not name.isprintable():
        raise Invalid("file_name_invalid", "Give the file's name", field="file_name")
    ext = name[name.rfind("."):].lower() if "." in name else ""
    if ext not in EXTENSIONS:
        raise Invalid("file_type_not_allowed", "Upload a PDF, or a JPG, PNG or HEIC photo", field="file_name")
    most = int(value_on(uow.tx, "imports.max_file_bytes", today))
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or not 0 < size_bytes <= most:
        raise Invalid("file_too_large", f"The file can be at most {most // MB} MB", field="size_bytes")
    file_id = uuid7()
    uow.tx.execute(
        text("insert into imports.own_ai_files (id, business_id, s3_key, file_name, size_bytes, kind, created_by)"
             " values (:i, :b, :k, :n, :z, :kind, :me)"),
        {"i": file_id, "b": _business(uow), "k": storage.key_for(_business(uow), "uploads", file_id), "n": name,
         "z": size_bytes, "kind": EXTENSIONS[ext][0], "me": uow.principal.user_id})
    return get_file(uow, file_id)


def received(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> AiFile:
    """The complete route: the store is asked, never the client. Calling it again returns the file unchanged."""
    f = get_file(uow, file_id, lock=True)
    if f.status == "rejected":
        raise Conflict("upload_closed", "This upload was closed. Upload the file again")
    if f.status != "pending":
        return f
    info = storage.get_store().head(_business(uow), storage.check_key(_business(uow), f.s3_key))
    if info is None:
        raise Conflict("upload_not_received", "The file hasn't finished uploading. Upload it again")
    most = int(value_on(uow.tx, "imports.max_file_bytes", today))
    if not 0 < info.size <= most:
        raise Invalid("file_too_large", f"The file can be at most {most // MB} MB", field="size_bytes")
    if info.size != f.size_bytes:
        raise Conflict("upload_size_mismatch", "The uploaded file isn't the one you chose. Upload it again")
    _set(uow, file_id, status="received")
    audit.record(uow, "imports.own_ai_file_received", "own_ai_file", file_id, data={"file_id": str(file_id)})
    return get_file(uow, file_id)


def _set(uow: UnitOfWork, file_id: uuid.UUID, **cols) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    uow.tx.execute(text(f"update imports.own_ai_files set {sets}, updated_at = now() where id = :f and business_id = :b"),
                   {**cols, "f": file_id, "b": _business(uow)})


def reject(uow: UnitOfWork, file_id: uuid.UUID, reason: str) -> None:
    _set(uow, file_id, status="rejected", reject_reason=reason)
    audit.record(uow, "imports.own_ai_file_rejected", "own_ai_file", file_id,
                 data={"file_id": str(file_id), "reason": reason})


def _is_image(content: bytes) -> bool:
    return content.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or content.startswith(b"ftyp", HEIC_BRAND_AT)


def process(uow: UnitOfWork, file_id: uuid.UUID) -> AiFile:
    """The parse job's body: from a received file to its drafts, in the job's transaction, so a crash leaves it
    received and the retry starts again."""
    f = get_file(uow, file_id, lock=True)
    if f.status in ("read", "rejected"):
        return f  # a redelivery
    content = storage.get_store().get_bytes(_business(uow), storage.check_key(_business(uow), f.s3_key))
    if len(content) != f.size_bytes:
        reject(uow, file_id, "upload_changed")
        return get_file(uow, file_id)
    if f.kind == "pdf" and not content.startswith(PDF_MAGIC):
        reject(uow, file_id, "not_a_pdf")
        return get_file(uow, file_id)
    if f.kind == "image" and not _is_image(content):
        reject(uow, file_id, "not_an_image")
        return get_file(uow, file_id)
    sha = hashlib.sha256(content).hexdigest()
    if uow.tx.execute(text("select 1 from imports.own_ai_files where business_id = :b and checksum_sha256 = :s"
                           " and status = 'read' and id <> :f"), {"b": _business(uow), "s": sha, "f": file_id}).first():
        reject(uow, file_id, "already_uploaded")
        return get_file(uow, file_id)
    today = get_clock().today()
    pages = 1
    text_read = None
    if f.kind == "pdf":
        # The sandbox opens the untrusted PDF first (bombs, encryption, page caps) and counts its pages. The AI reads
        # the file itself; the text read fills the drafts only when AI did not read it (#867).
        try:
            text_read = read_sandboxed(content, pdf_limits(uow.tx, today), value_on(uow.tx, "hsn.pattern", today).pattern,
                                       max_memory_bytes=int(value_on(uow.tx, "imports.pdf.max_memory_mb", today)) * MB)
            pages = text_read.page_count
        except PdfRefused as refused:
            reject(uow, file_id, PDF_REJECTS.get(refused.code, "read_failed"))
            return get_file(uow, file_id)
    invoices, reader_id, skip = _read(uow, file_id, content, today, pages)
    if not invoices and text_read is not None and text_read.invoices and not text_read.unreadable_pages:
        invoices, reader_id, skip = tuple(derive(inv) for inv in text_read.invoices), TEXT_READER, None
        unit = marketplace_default_unit(uow.tx, "own_invoices")  # the unit chosen for PDFs that print none (#852)
        if unit:
            invoices = tuple(replace(inv, lines=tuple(ln if ln.unit else replace(ln, unit=unit) for ln in inv.lines))
                             for inv in invoices)
    _set(uow, file_id, status="read", checksum_sha256=sha)
    if not invoices:
        _insert_draft(uow, file_id, 1, "none", skip, pages=[1], doc_type=None, values={},
                      unclear=[x for x in DOC_FIELDS if x != "original_number"], lines=())
    for n, inv in enumerate(invoices, 1):
        values = {name: getattr(inv, name) for name in DOC_FIELDS}
        _insert_draft(uow, file_id, n, reader_id, None, pages=list(inv.pages), doc_type=inv.doc_type, values=values,
                      unclear=sorted(inv.unclear), lines=inv.lines)
    audit.record(uow, "imports.own_ai_file_read", "own_ai_file", file_id,
                 data={"file_id": str(file_id), "drafts": max(len(invoices), 1), "reader": reader_id,
                       "outcome": skip or "read"})
    return get_file(uow, file_id)


def _reserve(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> str | None:
    """The spend caps (#728, #732), taken BEFORE the call and never given back: every call is paid for. Per business
    per month for own sales invoices (`imports.own_invoices.ai_reads_per_month`, apart from purchase bills); per person
    per day and for the whole of Kartaa per day, shared with the purchase bill reader (the same counters)."""
    tx = uow.tx
    tx.execute(text("select pg_advisory_xact_lock(hashtextextended('own_ai_read:' || cast(:b as text), 0))"),
               {"b": _business(uow)})
    used = tx.execute(
        text("select count(*) from imports.own_ai_files where business_id = :b and ai_read_at >= :m and id <> :f"),
        {"b": _business(uow), "m": today.replace(day=1), "f": file_id}).scalar_one()
    if used >= int(value_on(tx, "imports.own_invoices.ai_reads_per_month", today)):
        return "monthly_reads_used"
    uploader = str(tx.execute(text("select created_by from imports.own_ai_files where id = :f and business_id = :b"),
                              {"f": file_id, "b": _business(uow)}).scalar_one())
    reached = reserve_daily_ai_read(uploader, _ai_day_start(get_clock().now()),
                                    int(value_on(tx, "imports.purchase.ai_reads_per_user_per_day", today)),
                                    int(value_on(tx, "imports.purchase.ai_reads_platform_per_day", today)))
    if reached is None:
        _set(uow, file_id, ai_read_at=get_clock().now())
    return reached


def _read(uow: UnitOfWork, file_id: uuid.UUID, content: bytes, today: date, pages: int):
    """(invoices, reader id, skip code). Never rejects the file: anything that stops the AI gives the blank draft."""
    reader = get_bill_reader()
    if reader is None or not enabled(uow, today):
        return (), "none", "reader_off"
    practice = getattr(reader, "practice", False)
    media = media_of(content)
    outcome = None
    if media is None:
        outcome = "file_kind_not_read"
    elif media == "pdf" and pages > int(value_on(uow.tx, "imports.purchase.ai_max_pages", today)):
        outcome = "too_many_pages"
    elif not practice:
        outcome = _reserve(uow, file_id, today)
    if outcome is None:
        try:
            result = reader.read(content, media, pdf_limits(uow.tx, today), kind="sale")
            if result.invoices:
                return result.invoices, reader.id, None
            outcome = "nothing_read"
        except PdfRefused as refused:
            outcome = refused.code  # a fixed code, never a value read
    audit.record(uow, "imports.own_ai_read_skipped", "own_ai_file", file_id,
                 data={"file_id": str(file_id), "reader": reader.id, "outcome": outcome})
    return (), "none", outcome


def _insert_draft(uow: UnitOfWork, file_id: uuid.UUID, ordinal: int, reader_id: str, skip: str | None, *,
                  pages: list[int], doc_type: str | None, values: dict, unclear: list[str], lines) -> None:
    out_lines = [{"page": ln.page, **{k: getattr(ln, k) for k in LINE_FIELDS}, "unclear": sorted(ln.unclear)}
                 for ln in lines]
    uow.tx.execute(
        text("insert into imports.own_ai_drafts (id, business_id, file_id, ordinal, reader_id, skip_reason, pages,"
             " doc_type, seller_gstin, doc_number, doc_date, original_number, buyer_gstin, place_of_supply,"
             " invoice_total, unclear, lines) values (:i, :b, :f, :o, :r, :s, :pg, :dt, :sg, :n, :d, :on, :bg, :pos,"
             " :t, :u, cast(:l as jsonb))"),
        {"i": uuid7(), "b": _business(uow), "f": file_id, "o": ordinal, "r": reader_id, "s": skip, "pg": pages,
         "dt": doc_type, "sg": values.get("seller_gstin"), "n": values.get("doc_number"), "d": values.get("doc_date"),
         "on": values.get("original_number"), "bg": values.get("buyer_gstin"), "pos": values.get("place_of_supply"),
         "t": values.get("invoice_total"), "u": unclear, "l": json.dumps(out_lines)})


# --------------------------------------------------------------------------------------------------------- drafts


@dataclass(frozen=True)
class Draft:
    id: uuid.UUID
    file_id: uuid.UUID
    file_name: str
    ordinal: int
    reader_id: str
    skip_reason: str | None
    pages: list[int]
    doc_type: str | None
    seller_gstin: str | None
    doc_number: str | None
    doc_date: str | None
    original_number: str | None
    buyer_gstin: str | None
    place_of_supply: str | None
    invoice_total: str | None
    unclear: list[str]
    lines: list[dict]
    decision: str | None
    created_at: datetime

    @property
    def skip_message(self) -> str | None:
        return None if self.skip_reason is None else SKIP_MESSAGES.get(self.skip_reason, _FAILED)

    @property
    def practice(self) -> bool:
        return self.reader_id == "ai_practice_v1"


_DRAFT_COLUMNS = ("d.id, d.file_id, f.file_name, d.ordinal, d.reader_id, d.skip_reason, d.pages, d.doc_type,"
                  " d.seller_gstin, d.doc_number, d.doc_date, d.original_number, d.buyer_gstin, d.place_of_supply,"
                  " d.invoice_total, d.unclear, d.lines,"
                  " (select r.decision from imports.own_ai_reviews r where r.draft_id = d.id and r.business_id = d.business_id)"
                  " as decision, d.created_at")
_DRAFT_FROM = (" from imports.own_ai_drafts d join imports.own_ai_files f on f.id = d.file_id"
               " and f.business_id = d.business_id where d.business_id = :b")


def _draft(row) -> Draft:
    cols = dict(row._mapping)
    cols["unclear"] = list(cols["unclear"])
    cols["pages"] = list(cols["pages"])
    cols["lines"] = list(cols["lines"] or [])
    return Draft(**cols)


def get_draft(uow: UnitOfWork, draft_id: uuid.UUID) -> Draft:
    row = uow.tx.execute(text(f"select {_DRAFT_COLUMNS}{_DRAFT_FROM} and d.id = :d"),
                         {"b": _business(uow), "d": draft_id}).one_or_none()
    if row is None:
        raise Deny("not_found")
    return _draft(row)


def list_drafts(uow: UnitOfWork, limit: int, offset: int, file_id: uuid.UUID | None = None,
                open_only: bool = False) -> tuple[list[Draft], bool]:
    rows = uow.tx.execute(
        text(f"select {_DRAFT_COLUMNS}{_DRAFT_FROM} and (cast(:f as uuid) is null or d.file_id = :f)"
             + (" and not exists (select 1 from imports.own_ai_reviews r where r.draft_id = d.id"
                " and r.business_id = d.business_id)" if open_only else "")
             + " order by d.created_at desc, d.ordinal limit :n offset :o"),
        {"b": _business(uow), "f": file_id, "n": limit + 1, "o": offset}).all()
    return [_draft(r) for r in rows[:limit]], len(rows) > limit


# --------------------------------------------------------------------------------------------------------- checks


@dataclass(frozen=True)
class LineIn:
    hsn: str
    quantity: str
    unit: str
    taxable_value: str
    gst_rate: str
    igst: str = "0"
    cgst: str = "0"
    sgst: str = "0"
    cess: str = "0"


@dataclass(frozen=True)
class InvoiceIn:
    """An invoice as the seller confirms it. Amounts are decimal text, parsed here, never floats."""

    doc_type: str
    doc_number: str
    doc_date: date
    place_of_supply: str
    lines: list[LineIn]
    buyer_gstin: str | None = None
    original_number: str | None = None
    original_date: date | None = None
    invoice_total: str | None = None


@dataclass(frozen=True)
class Finding:
    code: str
    level: str  # "block" refuses the confirm; "difference" needs the seller's tick; "info" only tells
    message: str
    line_no: int | None = None
    field: str | None = None


@dataclass(frozen=True)
class CheckResult:
    findings: list[Finding] = field(default_factory=list)
    return_month: str | None = None  # "2026-11": the month whose GSTR-1 the invoice goes into, by its date

    @property
    def blocked(self) -> bool:
        return any(f.level == "block" for f in self.findings)

    @property
    def differences(self) -> bool:
        return any(f.level == "difference" for f in self.findings)


def _dec(value, name: str, line_no: int | None, findings: list[Finding], *, blank_zero: bool = False) -> Decimal | None:
    raw = "" if value is None else str(value).strip().replace(",", "")
    if raw == "" and blank_zero:
        return Decimal()
    if not _AMOUNT.match(raw):
        findings.append(Finding("amount_invalid", "block", "Enter a number", line_no, name))
        return None
    try:
        out = Decimal(raw)
    except InvalidOperation:
        findings.append(Finding("amount_invalid", "block", "Enter a number", line_no, name))
        return None
    if out < 0:
        findings.append(Finding("amount_negative", "block", "Enter the amount without a minus sign", line_no, name))
        return None
    return out


def _states(uow: UnitOfWork, today: date) -> dict[str, str]:
    out: dict[str, str] = {}
    for code, name in state_codes(uow.tx, today):
        out[code.casefold()] = code
        out[" ".join(name.split()).casefold()] = code
    return out


def _money(value: Decimal) -> str:
    return f"{value.quantize(PAISA, ROUND_HALF_UP)}"


def own_gstin(uow: UnitOfWork) -> str | None:
    card = business_card(uow.tx, [_business(uow)])
    return card[0].gstin if card else None


def _duplicate(uow: UnitOfWork, gstin: str, kind: str, number: str, fy: str) -> bool:
    """The same number, kind and financial year already in Kartaa: one confirmed from an Excel, a PDF, a marketplace
    report or an earlier AI invoice, a live invoice or note issued in Kartaa (sales' view of its filed documents),
    or one issued in Kartaa and then cancelled, whose number can't be used again that year (#734). A practice
    document is in neither sales view."""
    params = {"b": _business(uow), "g": gstin, "k": kind, "f": fy, "key": documents.fold(number)}
    tx = uow.tx
    if tx.execute(text("select 1 from imports.documents where business_id = :b and gstin = :g and doc_kind = :k"
                       " and fy = :f and doc_key = :key limit 1"), params).first():
        return True
    return tx.execute(
        text("select 1 from sales.v_filing_lines where business_id = :b and gstin = :g and doc_kind = :k and fy = :f"
             " and upper(regexp_replace(doc_number, '\\s', '', 'g')) = :key"
             " union all"
             " select 1 from sales.v_cancelled_documents where business_id = :b and gstin = :g and doc_kind = :k"
             " and fy = :f and upper(regexp_replace(doc_number, '\\s', '', 'g')) = :key limit 1"),
        params).first() is not None


def check(uow: UnitOfWork, draft: Draft, inv: InvoiceIn, today: date) -> CheckResult:
    """The checks on what the seller is about to confirm. Read-only; the same input gives the same answer."""
    tx = uow.tx
    f: list[Finding] = []
    gstin = own_gstin(uow)
    if not gstin:
        f.append(Finding("own_gstin_missing", "block", "Add your GSTIN in Business setup first."))
    read = (draft.seller_gstin or "").strip().upper()
    if gstin and read and read != gstin:
        f.append(Finding("seller_gstin_not_yours", "block",
                         "The invoice shows a seller GSTIN that isn't yours. Only your own sales invoices go here.",
                         field="seller_gstin"))
    kind = DOC_TYPES.get(inv.doc_type)
    if kind is None:
        f.append(Finding("doc_type_invalid", "block", "Choose Invoice, Credit note or Debit note", field="doc_type"))
    number = (inv.doc_number or "").strip()
    pattern = value_on(tx, NUMBER_PATTERN_KEY, today)
    if not number:
        f.append(Finding("doc_number_missing", "block", "Enter the invoice number", field="doc_number"))
    elif len(number) > 40 or (pattern is not None and not pattern.fullmatch(number)):
        f.append(Finding("doc_number_format", "block",
                         "This number doesn't fit the GST rules: at most 16 letters, digits, / and -.",
                         field="doc_number"))
    if inv.doc_date > today:
        f.append(Finding("date_in_future", "block", "The invoice date is in the future.", field="doc_date"))
    if kind in ("credit_note", "debit_note") and not (inv.original_number or "").strip():
        f.append(Finding("original_missing", "block", "Enter the invoice this note corrects", field="original_number"))
    buyer = (inv.buyer_gstin or "").strip().upper() or None
    if buyer is not None:
        res = check_gstin(buyer, own=False)
        if not res.ok:
            f.append(Finding("buyer_gstin_invalid", "block",
                             "This GSTIN isn't valid: check each character (the last one is a check digit).",
                             field="buyer_gstin"))
        elif gstin and buyer == gstin:
            f.append(Finding("buyer_is_seller", "block", "The buyer GSTIN is your own GSTIN.", field="buyer_gstin"))
    states = _states(uow, today)
    pos = states.get(" ".join((inv.place_of_supply or "").split()).casefold())
    if pos is None:
        f.append(Finding("place_of_supply_unknown", "block", "Choose the state of supply", field="place_of_supply"))
    if not inv.lines:
        f.append(Finding("no_lines", "block", "Add at least one line"))
    if len(inv.lines) > MAX_LINES:
        f.append(Finding("too_many_lines", "block", f"An invoice can have at most {MAX_LINES} lines here"))

    hsn_pattern = value_on(tx, "hsn.pattern", today)
    min_digits = hsn_min_digits(tx, inv.doc_date) if inv.doc_date <= today else 0
    max_diff = Decimal(str(value_on(tx, "imports.cgst_sgst_max_diff", today) or 0))
    inter = None if pos is None or not gstin else pos != gstin[:2]
    total = Decimal()
    sums_ok = True
    for no, ln in enumerate(inv.lines[:MAX_LINES], 1):
        if not hsn_pattern.fullmatch((ln.hsn or "").strip()):
            f.append(Finding("hsn_invalid", "block", "Enter the HSN or SAC code, digits only", no, "hsn"))
        elif len(ln.hsn.strip()) < min_digits:
            f.append(Finding("hsn_too_short", "block",
                             f"Your turnover needs at least {min_digits} HSN digits on this date. Enter the full code.",
                             no, "hsn"))
        if not (ln.unit or "").strip():
            f.append(Finding("unit_missing", "block", "Enter the unit, for example PCS or NOS", no, "unit"))
        qty = _dec(ln.quantity, "quantity", no, f)
        if qty is not None and qty == 0:
            f.append(Finding("quantity_zero", "block", "Enter the quantity", no, "quantity"))
        taxable = _dec(ln.taxable_value, "taxable_value", no, f)
        rate = _dec(ln.gst_rate, "gst_rate", no, f)
        if rate is not None and rate > 100:
            f.append(Finding("rate_invalid", "block", "Enter the GST rate as a percent, for example 18", no, "gst_rate"))
        heads = {h: _dec(getattr(ln, h), h, no, f, blank_zero=True) for h in ("igst", "cgst", "sgst", "cess")}
        if None in (taxable, rate) or None in heads.values():
            sums_ok = False
            continue
        igst, cgst, sgst, cess = heads["igst"], heads["cgst"], heads["sgst"], heads["cess"]
        total += taxable + igst + cgst + sgst + cess
        if igst and (cgst or sgst):
            f.append(Finding("igst_and_cgst", "block", "A line has IGST, or CGST and SGST, not both", no, "igst"))
            continue
        if abs(cgst - sgst) > max_diff:
            f.append(Finding("cgst_sgst_differ", "block", "CGST and SGST must be equal", no, "sgst"))
        expected = (taxable * rate / 100).quantize(PAISA, ROUND_HALF_UP)
        charged = igst + cgst + sgst
        if charged != expected:
            f.append(Finding("tax_not_rate", "difference",
                             f"Tax {_money(charged)} is not {_money(rate)}% of {_money(taxable)} ({_money(expected)}).",
                             no, "igst" if igst else "cgst"))
        if inter is True and (cgst or sgst):
            f.append(Finding("heads_vs_place", "difference",
                             "The buyer's state is not yours, so IGST is expected, not CGST and SGST.", no, "cgst"))
        elif inter is False and igst:
            f.append(Finding("heads_vs_place", "difference",
                             "The buyer's state is yours, so CGST and SGST are expected, not IGST.", no, "igst"))
    if inv.invoice_total not in (None, "") and sums_ok:
        stated = _dec(inv.invoice_total, "invoice_total", None, f)
        if stated is not None and stated != total:
            f.append(Finding("total_differs", "difference",
                             f"The lines add up to {_money(total)}, but the invoice total is {_money(stated)}.",
                             field="invoice_total"))
    if gstin and kind and number and not any(x.code in ("doc_number_format",) for x in f):
        if _duplicate(uow, gstin, kind, number, fy_of(inv.doc_date)):
            f.append(Finding("duplicate", "block",
                             f"{inv.doc_type} {number} is already in Kartaa for financial year {fy_of(inv.doc_date)}.",
                             field="doc_number"))
    return CheckResult(f, inv.doc_date.strftime("%Y-%m"))


# -------------------------------------------------------------------------------------------------------- decide


@dataclass(frozen=True)
class Confirmed:
    review_id: uuid.UUID
    draft_id: uuid.UUID
    run_id: uuid.UUID
    documents: int
    lines: int
    return_month: str


def _decided(uow: UnitOfWork, draft_id: uuid.UUID) -> None:
    uow.tx.execute(text("select pg_advisory_xact_lock(hashtextextended('own_ai_draft:' || cast(:d as text), 0))"),
                   {"d": draft_id})
    if uow.tx.execute(text("select 1 from imports.own_ai_reviews where business_id = :b and draft_id = :d"),
                      {"b": _business(uow), "d": draft_id}).first():
        raise Conflict("draft_decided", "This invoice has already been confirmed or set aside.")


def _table(inv: InvoiceIn, gstin: str, review_id: uuid.UUID) -> SourceTable:
    """The confirmed invoice in the Excel template's columns. Its checksum is the review's, so it is its own run."""
    headers = [c.header for c in COLUMNS]
    rows = [headers]
    for ln in inv.lines:
        cells = {
            "Seller GSTIN": gstin, "Document type": inv.doc_type, "Document number": inv.doc_number.strip(),
            "Document date": inv.doc_date.strftime("%d-%m-%Y"),
            "Original invoice number": (inv.original_number or "").strip(),
            "Original invoice date": inv.original_date.strftime("%d-%m-%Y") if inv.original_date else "",
            "Buyer GSTIN": (inv.buyer_gstin or "").strip().upper(), "Place of supply": inv.place_of_supply.strip(),
            "HSN": ln.hsn.strip(), "Quantity": str(ln.quantity).strip(), "Unit": ln.unit.strip(),
            "Taxable value": str(ln.taxable_value).strip(), "GST rate %": str(ln.gst_rate).strip(),
            "IGST": str(ln.igst or "").strip(), "CGST": str(ln.cgst or "").strip(),
            "SGST/UTGST": str(ln.sgst or "").strip(), "Cess": str(ln.cess or "").strip(),
            "Invoice total": str(inv.invoice_total or "").strip(),
        }
        rows.append([cells.get(h, "") for h in headers])
    digest = hashlib.sha256(f"own_ai_review:{review_id}".encode()).hexdigest()
    return SourceTable(filename=f"AI invoice {inv.doc_number.strip()[:40]}", checksum_sha256=digest, sheet=SHEET,
                       rows=rows)


def confirm(uow: UnitOfWork, draft_id: uuid.UUID, inv: InvoiceIn, amounts_as_printed: bool, clock: Clock) -> Confirmed:
    """Checks, then stages and confirms the one invoice through the upload confirm, all in this transaction. A block,
    an unticked difference or any refusal of the upload confirm (a filed month, a hold) leaves nothing behind."""
    today = clock.today()
    draft = get_draft(uow, draft_id)
    _decided(uow, draft_id)
    result = check(uow, draft, inv, today)
    if result.blocked:
        raise Invalid("invoice_check_failed", next(x.message for x in result.findings if x.level == "block"))
    if result.differences and not amounts_as_printed:
        raise Conflict("amounts_not_accepted",
                       "Some amounts don't add up. Correct them, or tick that the invoice really shows these amounts.")
    gstin = own_gstin(uow)
    review_id = uuid7()
    table = _table(inv, gstin, review_id)
    f = get_file(uow, draft.file_id)
    upload_id = uuid7()
    uow.tx.execute(
        text("insert into imports.uploads (id, business_id, section, s3_key, file_name, size_bytes, created_by)"
             " values (:i, :b, :s, :k, :n, :z, :me)"),
        {"i": upload_id, "b": _business(uow), "s": SECTION, "k": f.s3_key, "n": f.file_name, "z": f.size_bytes,
         "me": uow.principal.user_id})
    try:
        runs = stage_tables(uow, upload_id=upload_id, readers=[OwnAiReader()], tables=[table], today=today)
    except Refused as refused:  # a code only; check() has already caught a GSTIN that is not the business's
        raise Conflict("invoice_confirm_blocked", "This invoice can't be added. Check the seller GSTIN.") from refused
    run_id = runs[0].id
    uow.tx.execute(text("update imports.uploads set status = 'parsed', checksum_sha256 = :c, run_id = :r,"
                        " updated_at = now() where id = :u and business_id = :b"),
                   {"c": table.checksum_sha256, "r": run_id, "u": upload_id, "b": _business(uow)})
    chk = run_confirm.check(uow, run_id, today)
    if not chk.can_confirm:
        first = chk.blockers[0] if chk.blockers else None
        raise Conflict("invoice_confirm_blocked", first.label if first else "This invoice can't be added yet.")
    done = run_confirm.confirm(uow, run_id, {}, clock)
    uow.tx.execute(
        text("insert into imports.own_ai_reviews (id, business_id, draft_id, decision, run_id, upload_id, doc_number,"
             " doc_date, created_by) values (:i, :b, :d, 'confirmed', :r, :u, :n, :dd, :me)"),
        {"i": review_id, "b": _business(uow), "d": draft_id, "r": run_id, "u": upload_id,
         "n": inv.doc_number.strip()[:40], "dd": inv.doc_date, "me": uow.principal.user_id})
    audit.record(uow, "imports.own_ai_confirmed", "own_ai_draft", draft_id,
                 data={"draft_id": str(draft_id), "review_id": str(review_id), "run_id": str(run_id),
                       "lines": len(inv.lines), "differences_accepted": result.differences,
                       "fields_changed": _changed_fields(draft, inv)})
    return Confirmed(review_id, draft_id, run_id, done.documents, done.lines, result.return_month or "")


def _changed_fields(draft: Draft, inv: InvoiceIn) -> list[str]:
    """Names (never values) of the document fields the seller changed from what was read, for the audit row."""
    sent = {"doc_number": inv.doc_number, "doc_date": inv.doc_date.strftime("%d-%m-%Y"),
            "buyer_gstin": inv.buyer_gstin, "place_of_supply": inv.place_of_supply,
            "invoice_total": inv.invoice_total, "original_number": inv.original_number}
    return sorted(k for k, v in sent.items() if (v or None) != (getattr(draft, k) or None))


def set_aside(uow: UnitOfWork, draft_id: uuid.UUID) -> Draft:
    get_draft(uow, draft_id)
    _decided(uow, draft_id)
    uow.tx.execute(
        text("insert into imports.own_ai_reviews (id, business_id, draft_id, decision, created_by)"
             " values (:i, :b, :d, 'set_aside', :me)"),
        {"i": uuid7(), "b": _business(uow), "d": draft_id, "me": uow.principal.user_id})
    audit.record(uow, "imports.own_ai_set_aside", "own_ai_draft", draft_id, data={"draft_id": str(draft_id)})
    return get_draft(uow, draft_id)
