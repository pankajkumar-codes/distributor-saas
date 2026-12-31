"""Purchase invoices (R2-M2): upload, reading, and the business's review before anything is confirmed.

A business uploads a supplier's invoice, as a PDF or as a photo of a paper bill. A PDF with a text layer is read in the
sandbox by the same reader as the own-invoice PDFs. A photo, or a scan, is read by the AI bill reader when it is switched
on for this environment (#595, D-134, `bill_reader.py`); otherwise, or when that reading fails, it is stored and gets one
blank draft the business types in. Whatever was read, or
left blank, is shown to the business on a review screen. The business confirms with the values it checked, or discards.
Nothing here reaches the catalog or stock: a confirmed purchase is the input to R2-M3.

Drafts and reviews are insert-only. Every confirmed line points back to the draft line it came from (none when the
business typed it in) and every draft to the file and its pages, so a value can be traced to the paper. Values read and
values typed never reach a log or an audit row from here; only ids, counts and field names do.
"""

import hashlib
import io
import uuid
import zipfile
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from decimal import Decimal
import re

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.catalog.interface import (ConfirmedPurchaseLine, NewCatalogItem, fold_name, product_for_line,
                                           products_named, receive_confirmed_purchase_line)
from app.modules.business.interface import check_gstin, fy_of, gstin_message, gstin_pan
from app.modules.refdata import value_on
from platform_common import audit, storage
from platform_common.clock import get_clock, month_start
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.paging import order_by
from platform_common.uow import UnitOfWork
from platform_common.uow import side_session_factory as uow_side_factory

from . import uploads
from .bill_reader import get_bill_reader, media_of
from .pdf import PdfRefused
from .pdf.sandbox import read_sandboxed
from .reading import MB, PDF_REJECTS, pdf_limits

MAX_FILE_NAME = 255
PDF_MAGIC = b"%PDF-"
HEIC_BRAND_AT = len(b"\x00\x00\x00\x00")  # an ISO-media file names its brand right after the 4-byte box size
EXTENSIONS = {
    ".pdf": ("pdf", "application/pdf"),
    ".jpg": ("image", "image/jpeg"),
    ".jpeg": ("image", "image/jpeg"),
    ".png": ("image", "image/png"),
    ".heic": ("image", "image/heic"),
}
REJECT_MESSAGES = {
    "not_a_pdf": "This file isn't a PDF.",
    "not_an_image": "This file isn't a photo we can keep. Use a JPG, PNG or HEIC picture.",
    "already_uploaded": "You have already uploaded this exact file.",
    "pdf_encrypted": "This PDF is password protected. Save an unprotected copy and upload it again.",
    "pdf_ambiguous": "We couldn't tell where one invoice ends and the next begins. Upload each invoice as its own PDF.",
    "pdf_too_big": "This PDF has more pages or invoices than we can read at once. Split it and upload the parts.",
    "pdf_too_complex": "This PDF is too complex for us to read here. Upload it as a photo, or type the lines.",
    "upload_changed": "The file in storage isn't the one you chose. Upload it again.",
    "read_failed": "We couldn't read this file. Try uploading it again, or contact support.",
    "not_allowed": "Whoever started this upload can no longer upload files.",
}
# D-129: goods the business will sell, or setup and business use (no stock); D-226: a marketplace's own fee invoices
# (no stock either, counted for the GSTR-3B credit exactly like setup and business use)
PURPOSES = ("resale", "business_use", "marketplace_fees")
FEE_MARKETPLACES = ("amazon", "flipkart", "meesho")  # refdata purchases.marketplace_fee_pan.<name>: only PANs seen on real fee invoices
DOC_FIELDS = ("seller_gstin", "doc_number", "doc_date", "invoice_total")  # what a draft must show, read or not
_FIELD_NAME = {"seller_gstin": "supplier_gstin"}


@dataclass(frozen=True)
class PurchaseFile:
    id: uuid.UUID
    file_name: str
    size_bytes: int
    kind: str
    status: str
    reject_reason: str | None
    s3_key: str
    created_at: datetime
    purpose: str = "resale"

    @property
    def reject_message(self) -> str | None:
        return None if self.reject_reason is None else REJECT_MESSAGES.get(self.reject_reason, "We couldn't read this file.")


@dataclass(frozen=True)
class DraftLine:
    id: uuid.UUID
    line_no: int
    page: int
    description: str | None  # as read (D-108): the product name the screen offers, for the business to check
    hsn: str | None
    quantity: str | None
    unit: str | None
    taxable_value: str | None
    gst_rate: str | None
    igst: str | None
    cgst: str | None
    sgst: str | None
    cess: str | None
    unclear: list[str]
    match: "ProductMatch | None" = None  # an existing product with this line's name, offered for goods to sell


@dataclass(frozen=True)
class ProductMatch:
    """The one active product whose name is the read description (case and spaces folded). A suggestion the screen shows
    and the business can change; nothing is received into it until the business confirms."""

    product_id: uuid.UUID
    code: str
    name: str


@dataclass(frozen=True)
class Draft:
    id: uuid.UUID
    file_id: uuid.UUID
    file_name: str
    ordinal: int
    reader_id: str
    pages: list[int]
    doc_type: str | None
    supplier_gstin: str | None
    doc_number: str | None
    doc_date: str | None
    invoice_total: str | None
    unclear: list[str]
    lines: list[DraftLine]
    supplier_name: str | None  # as read (the AI bill reader #595, or the "for <supplier>" line #851), to check
    decision: str | None  # None until the business has confirmed, discarded or recorded it as a note ("noted", #890)
    purpose: str = "resale"  # the section the file was uploaded under
    ai_outcome: str | None = None  # why the AI reader did not fill this in (#851): a fixed code, or None
    original_number: str | None = None  # #965: the invoice a credit or debit note prints that it is against


@dataclass(frozen=True)
class ItemIn:
    """What the business says about a new catalog item; the name and HSN are the line's own."""

    code: str
    uqc: str
    tax_category: str
    gst_rate: str | None = None
    rate_valid_from: date | None = None
    has_cess: bool = False


@dataclass(frozen=True)
class LineIn:
    """A line as the business confirms it. `draft_line_id` is None for a line it typed in."""

    draft_line_id: uuid.UUID | None
    product_id: uuid.UUID | None  # an existing catalog product, or None with `new_item`
    new_item: ItemIn | None  # a product to create from this line; exactly one of the two
    product_name: str  # for a business-use line, what it is ("Laptop", "Shop rent")
    hsn: str | None  # required for goods to sell; optional (HSN or SAC) for business use
    quantity: Decimal | None  # required for goods to sell; optional for business use (a service has none)
    unit: str | None
    taxable_value: Decimal
    gst_rate: Decimal
    igst: Decimal = Decimal()
    cgst: Decimal = Decimal()
    sgst: Decimal = Decimal()
    cess: Decimal = Decimal()


@dataclass(frozen=True)
class Confirmed:
    review_id: uuid.UUID
    draft_id: uuid.UUID
    supplier_gstin: str
    supplier_name: str | None
    doc_number: str
    doc_date: date
    invoice_total: Decimal | None
    line_count: int
    created_at: datetime
    received: tuple = ()  # per line: (line_no, product_id, created_product, price_needed), set at confirm
    warnings: tuple = ()  # (line_no, code): things worth a second look that never block the confirm
    purpose: str = "resale"
    reverse_charge: bool = False
    tax_total: Decimal = Decimal()  # IGST + CGST + SGST + cess over the lines, as confirmed
    received_on: date | None = None  # when the goods arrived, if not on the bill date: the credit's month (#550)


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


_FILE_COLUMNS = "id, file_name, size_bytes, kind, status, reject_reason, s3_key, created_at, purpose"


def get_file(uow: UnitOfWork, file_id: uuid.UUID, *, lock: bool = False) -> PurchaseFile:
    row = uow.tx.execute(
        text(f"select {_FILE_COLUMNS} from imports.purchase_files where id = :f and business_id = :b"
             + (" for update" if lock else "")), {"f": file_id, "b": _business(uow)}).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, or another business's file
    return PurchaseFile(*row)


def _purpose(purpose: str | None) -> str | None:
    if purpose is not None and purpose not in PURPOSES:
        raise Invalid("purpose_invalid", "Choose goods you'll sell, setup and business use, or marketplace fees",
                      field="purpose")
    return purpose


def fee_pans(tx, on: date) -> frozenset[str]:
    """The PANs of the marketplaces whose fee invoices go under Marketplace fees (D-226), from reference data."""
    return frozenset(str(value_on(tx, f"purchases.marketplace_fee_pan.{m}", on)) for m in FEE_MARKETPLACES)


def is_marketplace_fee(supplier_gstin: str | None, pans: frozenset[str]) -> bool:
    """Whether a bill from this supplier GSTIN is a marketplace's fee invoice: its PAN (characters 3 to 12) is listed.
    Only a suggestion for the section; nothing about the credit depends on it."""
    if not supplier_gstin:
        return False
    g = check_gstin(supplier_gstin, own=False)
    return g.ok and gstin_pan(g.normalised) in pans


def list_files(uow: UnitOfWork, limit: int, offset: int, purpose: str | None = None) -> tuple[list[PurchaseFile], bool]:
    rows = uow.tx.execute(
        text(f"select {_FILE_COLUMNS} from imports.purchase_files where business_id = :b"
             " and (cast(:p as text) is null or purpose = :p)"
             " order by created_at desc, id desc limit :n offset :o"),
        {"b": _business(uow), "p": _purpose(purpose), "n": limit + 1, "o": offset}).all()
    return [PurchaseFile(*r) for r in rows[:limit]], len(rows) > limit


def content_type_for(file_name: str) -> str:
    return EXTENSIONS[file_name[file_name.rfind("."):].lower()][1]


def start(uow: UnitOfWork, file_name: str, size_bytes: int, today: date, purpose: str = "resale") -> PurchaseFile:
    """A `pending` file and the exact key it must be posted to, under the section it was uploaded in."""
    purpose = _purpose(purpose) or "resale"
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
        text("insert into imports.purchase_files (id, business_id, s3_key, file_name, size_bytes, kind, created_by,"
             " purpose) values (:i, :b, :k, :n, :z, :kind, :me, :pu)"),
        {"i": file_id, "b": _business(uow), "k": storage.key_for(_business(uow), "uploads", file_id), "n": name,
         "z": size_bytes, "kind": EXTENSIONS[ext][0], "me": uow.principal.user_id, "pu": purpose})
    return get_file(uow, file_id)


MOVABLE = ("bill_to_you", "bill_marketplace_fee", "bill_by_seller")  # upload reject reasons that are a bill to the business (#905)
SELLER_MAY_SAY = ("no_text_layer", "photo")  # Kartaa could not look inside: only the seller knows it is a bill (#951)


def may_move(up: uploads.Upload) -> bool:
    """Whether an upload can be added to Purchases: a bill Kartaa recognised, or one of the seller's own files it could not
    read, which the seller says is a bill."""
    return (up.status == "rejected" and up.raw_deleted_at is None
            and (up.reject_reason in MOVABLE
                 or up.reject_reason in SELLER_MAY_SAY and up.section.startswith("own_invoices")))


def move(uow: UnitOfWork, file_ids: list[uuid.UUID], purpose: str) -> list[PurchaseFile]:
    """Moves bills that are not confirmed yet to the other section (#954, D-224): goods the business will sell, or setup
    and business use. All or none: if one of them is already confirmed or recorded as a supplier note, nothing moves
    and the refusal names it, since its products, stock and GSTR-2B record were made under its section. A file already
    in that section is left as it is. Each file row is locked, in id order, so a confirm of the same bill (which locks
    it too) happens wholly before or after the move. Only the file's section changes; its drafts are read again under
    the new section when opened."""
    purpose = _purpose(purpose)
    ids = sorted(set(file_ids))
    rows = uow.tx.execute(
        text(f"select {_FILE_COLUMNS} from imports.purchase_files where business_id = :b and id = any(:ids)"
             " order by id for update"), {"b": _business(uow), "ids": ids}).all()
    if len(rows) != len(ids):
        raise Deny("not_found")  # unknown, or another business's file
    files = [PurchaseFile(*r) for r in rows]
    decided = uow.tx.execute(
        text("select distinct f.file_name from imports.purchase_files f join imports.purchase_drafts d"
             " on d.file_id = f.id and d.business_id = f.business_id"
             " where f.business_id = :b and f.id = any(:ids) and (exists (select 1 from imports.purchase_reviews r"
             "   where r.draft_id = d.id and r.business_id = d.business_id and r.decision = 'confirmed')"
             " or exists (select 1 from imports.purchase_notes n where n.draft_id = d.id and n.business_id = d.business_id))"
             " order by f.file_name"), {"b": _business(uow), "ids": ids}).scalars().all()
    if decided:
        why = (f"Nothing was moved: already confirmed, so it stays in its section: {', '.join(decided)}."
               " Its products, stock and GSTR-2B check were made under that section.")
        raise Conflict("purchase_file_confirmed", why, fix=why)
    moved = []
    for f in files:
        if f.purpose != purpose:
            _set(uow, f.id, purpose=purpose)
            audit.record(uow, "imports.purchase_file_moved", "purchase_file", f.id,
                         data={"file_id": str(f.id), "purpose": purpose})
        moved.append(replace(f, purpose=purpose))
    return moved


def from_upload(uow: UnitOfWork, upload_id: uuid.UUID, today: date, purpose: str | None = None) -> PurchaseFile:
    """A bill uploaded on the sales screen (#905), added to Purchases under the section the seller says (#946). Unless
    told, a marketplace's bill for its own fees goes under Marketplace fees (D-226) and any other under Setup and business
    use: the stored file is copied into a new purchase file, received and ready to read. Pressing it
    again gives the same purchase file, and a bill already uploaded in Purchases gives that one, never a second (#951). An
    upload refused as a bill to the business moves, and so does a photo or a scan when the seller says it is a bill; a
    zip moves only when it holds exactly one PDF."""
    up = uploads.get(uow, upload_id, lock=True)
    found = uow.tx.execute(text("select id from imports.purchase_files where business_id = :b and source_upload_id = :u"),
                           {"b": _business(uow), "u": upload_id}).first()
    if found:
        return get_file(uow, found[0])
    if not may_move(up):
        raise Conflict("upload_not_a_bill", "Only a file Kartaa found to be a bill to your business can be added")
    content = storage.get_store().get_bytes(_business(uow), storage.check_key(_business(uow), up.s3_key))
    name = up.file_name
    if name.lower().endswith(".zip"):
        name, content = one_pdf(content, int(value_on(uow.tx, "imports.max_file_bytes", today)))
    if not (content.startswith(PDF_MAGIC) or _is_image(content)):
        raise Conflict("upload_not_a_bill", "Only a file Kartaa found to be a bill to your business can be added")
    if up.reject_reason in SELLER_MAY_SAY:
        uploads.mark_bill(uow, upload_id)
    have = uow.tx.execute(text("select id from imports.purchase_files where business_id = :b and checksum_sha256 = :s"
                               " and status = 'read'"),
                          {"b": _business(uow), "s": hashlib.sha256(content).hexdigest()}).scalar()
    if have:
        return get_file(uow, have)
    if purpose is None:
        purpose = "marketplace_fees" if up.reject_reason == "bill_marketplace_fee" else "business_use"
    f = start(uow, name, len(content), today, purpose)
    storage.get_store().put(_business(uow), storage.check_key(_business(uow), f.s3_key), content,
                            content_type_for(f.file_name))
    _set(uow, f.id, status="received", source_upload_id=upload_id)
    audit.record(uow, "imports.purchase_file_received", "purchase_file", f.id, data={"file_id": str(f.id)})
    return get_file(uow, f.id)


@dataclass(frozen=True)
class InPurchases:
    """Where a bill from the sales screen stands in Purchases (#951)."""

    file_id: uuid.UUID
    purpose: str
    state: str  # reading, not_read, to_check, confirmed, noted or discarded


def of_uploads(uow: UnitOfWork, ids: list[uuid.UUID]) -> dict[uuid.UUID, InPurchases]:
    """The purchase file each of these uploads was added as, or the one that holds the very same file (for a zip,
    the bill inside it, #956)."""
    if not ids:
        return {}
    rows = uow.tx.execute(
        text("select distinct on (u.id) u.id, f.id, f.purpose, case"
             " when f.status = 'rejected' then 'not_read' when f.status <> 'read' then 'reading'"
             " when exists (select 1 from imports.purchase_drafts d where d.file_id = f.id and d.business_id = :b"
             "   and not exists (select 1 from imports.purchase_reviews r where r.draft_id = d.id and r.business_id = :b)"
             "   and not exists (select 1 from imports.purchase_notes n where n.draft_id = d.id and n.business_id = :b))"
             " then 'to_check'"
             " when exists (select 1 from imports.purchase_drafts d join imports.purchase_reviews r on r.draft_id = d.id"
             "   and r.business_id = :b and r.decision = 'confirmed' where d.file_id = f.id and d.business_id = :b)"
             " then 'confirmed'"
             " when exists (select 1 from imports.purchase_drafts d join imports.purchase_notes n on n.draft_id = d.id"
             "   and n.business_id = :b where d.file_id = f.id and d.business_id = :b) then 'noted'"
             " else 'discarded' end"
             " from imports.uploads u join imports.purchase_files f on f.business_id = u.business_id"
             " and (f.source_upload_id = u.id or f.checksum_sha256 in (u.checksum_sha256, u.inner_sha256) and f.status = 'read')"
             " where u.business_id = :b and u.id = any(:ids) order by u.id, (f.source_upload_id = u.id) desc nulls last"),
        {"b": _business(uow), "ids": ids}).all()
    return {upload_id: InPurchases(*rest) for upload_id, *rest in rows}


def one_pdf(content: bytes, most: int) -> tuple[str, bytes]:
    """The name and bytes of the only file in a zip, a PDF."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            pdfs = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".pdf")]
            others = [i for i in z.infolist() if not i.is_dir() and not i.filename.lower().endswith(".pdf")]
            if len(pdfs) != 1 or others or pdfs[0].file_size > most:
                raise Conflict("upload_not_a_bill", "Only a zip holding one bill can be added")
            name = pdfs[0].filename.rsplit("/", 1)[-1][:MAX_FILE_NAME] or "bill.pdf"
            return name, z.read(pdfs[0])
    except (zipfile.BadZipFile, OSError, ValueError):
        raise Conflict("upload_not_a_bill", "Only a zip holding one bill can be added") from None


def received(uow: UnitOfWork, file_id: uuid.UUID, today: date) -> PurchaseFile:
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
    audit.record(uow, "imports.purchase_file_received", "purchase_file", file_id, data={"file_id": str(file_id)})
    return get_file(uow, file_id)


def _set(uow: UnitOfWork, file_id: uuid.UUID, **cols) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    uow.tx.execute(text(f"update imports.purchase_files set {sets}, updated_at = now() where id = :f and business_id = :b"),
                   {**cols, "f": file_id, "b": _business(uow)})


def reject(uow: UnitOfWork, file_id: uuid.UUID, reason: str) -> None:
    _set(uow, file_id, status="rejected", reject_reason=reason)
    audit.record(uow, "imports.purchase_file_rejected", "purchase_file", file_id,
                 data={"file_id": str(file_id), "reason": reason})


def _is_image(content: bytes) -> bool:
    return content.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")) or content.startswith(b"ftyp", HEIC_BRAND_AT)


def process(uow: UnitOfWork, file_id: uuid.UUID) -> PurchaseFile:
    """The parse job's body: from a received file to its drafts, in the job's transaction, so a crash leaves it
    received and the retry starts again."""
    f = get_file(uow, file_id, lock=True)
    if f.status in ("read", "rejected"):
        return f  # a redelivery
    content = storage.get_store().get_bytes(_business(uow), storage.check_key(_business(uow), f.s3_key))
    if len(content) != f.size_bytes:
        reject(uow, file_id, "upload_changed")
        return get_file(uow, file_id)
    sha = hashlib.sha256(content).hexdigest()
    if f.kind == "pdf" and not content.startswith(PDF_MAGIC):
        reject(uow, file_id, "not_a_pdf")
        return get_file(uow, file_id)
    if f.kind == "image" and not _is_image(content):
        reject(uow, file_id, "not_an_image")
        return get_file(uow, file_id)
    if uow.tx.execute(text("select 1 from imports.purchase_files where business_id = :b and checksum_sha256 = :s"
                           " and status = 'read' and id <> :f"), {"b": _business(uow), "s": sha, "f": file_id}).first():
        reject(uow, file_id, "already_uploaded")
        return get_file(uow, file_id)
    today = get_clock().today()
    invoices = ()
    reader_id = "none"
    pages = 0
    outcome = None
    if f.kind == "pdf":
        invoices, reader_id, pages = _read_pdf(uow, file_id, content, today)
    if not _complete(invoices):
        # A photo, a scan, or a PDF whose text did not give the whole bill (#851): the AI reader, when it is on. What
        # it cannot read is filled in from the text reading, which stays the answer when the AI gives nothing.
        read, ai_id, outcome = _read_picture(uow, file_id, content, today, pages)
        if read:
            invoices, reader_id = _merge(read, invoices), ai_id
    if outcome is not None and not re.fullmatch(r"[a-z_]{1,40}", outcome):
        outcome = "failed"
    _set(uow, file_id, status="read", checksum_sha256=sha, ai_outcome=outcome)
    if not invoices:
        _insert_draft(uow, file_id, 1, "none", pages=[1], doc_type=None, values={}, unclear=list(DOC_FIELDS), lines=())
    for n, inv in enumerate(invoices, 1):
        values = {name: getattr(inv, name) for name in DOC_FIELDS}
        values |= {"seller_name": inv.seller_name, "original_number": inv.original_number}
        _insert_draft(uow, file_id, n, reader_id, pages=list(inv.pages), doc_type=inv.doc_type, values=values,
                      unclear=sorted(inv.unclear & set(DOC_FIELDS)), lines=inv.lines)
    audit.record(uow, "imports.purchase_file_read", "purchase_file", file_id,
                 data={"file_id": str(file_id), "drafts": max(len(invoices), 1), "reader": reader_id})
    return get_file(uow, file_id)


def _read_pdf(uow: UnitOfWork, file_id: uuid.UUID, content: bytes, today):
    """The text-layer reader in the sandbox. A scan (a page with no text) or a PDF with no invoice in it is not
    refused: it becomes a blank draft the business fills in, because the file is the paper to check against."""
    tx = uow.tx
    try:
        result = read_sandboxed(content, pdf_limits(tx, today), value_on(tx, "hsn.pattern", today).pattern,
                                max_memory_bytes=int(value_on(tx, "imports.pdf.max_memory_mb", today)) * MB,
                                supplier_bill=True)
    except PdfRefused as refused:
        reject(uow, file_id, PDF_REJECTS.get(refused.code, "read_failed"))
        raise _Settled from None
    if result.unreadable_pages or not result.invoices:
        return (), "none", result.page_count
    return result.invoices, "pdf_text_v1", result.page_count


# Spend caps on the paid reader (#728). Every call to the model is counted, whatever it returned, because every call is
# paid for, and the count is taken BEFORE the call so parallel jobs cannot all pass the check and overshoot:
# - per business per month: `purchase_files.ai_read_at`, checked and set under a transaction advisory lock on the
#   business, so one business's AI reads run one at a time;
# - per person per day across all their businesses, and for the whole platform per day: `platform.rate_counters` rows
#   (UTC day windows, kept 48 hours), reserved by a conditional upsert in a short transaction on the side connection
#   that commits before the call (`uow.side_session_factory`), so the shared rows are never locked during a call.
# A file past any cap, or a PDF with more pages than `ai_max_pages`, is not sent and gets the blank draft to type in.
# A reservation is not given back when the call fails or the job retries: that call (or the attempt) may be paid for.
_AI_USER_BUCKET = "ai_bill_read:user:{}"  # an opaque user id, never an email (the worker holds no HMAC key)
_AI_PLATFORM_BUCKET = "ai_bill_read:platform"
_RESERVE = text(
    "insert into platform.rate_counters (bucket, window_start, count) values (:b, :w, 1)"
    " on conflict (bucket, window_start) do update set count = platform.rate_counters.count + 1"
    " where platform.rate_counters.count < :cap returning count")


class _CapReached(Exception):
    pass


def _ai_day_start(now: datetime) -> datetime:
    return datetime(now.year, now.month, now.day, tzinfo=UTC)  # a UTC day, as rate.hit's daily window would be


def reserve_daily_ai_read(uploader: str, day: datetime, user_cap: int, platform_cap: int,
                          business: tuple[str, int] | None = None) -> str | None:
    """One read reserved against the person's and the platform's daily caps, committed at once; or the cap that is
    reached (nothing reserved then). `business` is a bucket and the most reads left to it, counted the same way (#957). Atomic per row: two jobs at the last free read cannot both get it."""
    try:
        with uow_side_factory()() as s, s.begin():
            for bucket, cap, code in (*(() if business is None else ((*business, "monthly_reads_used"),)),
                                      (_AI_USER_BUCKET.format(uploader), user_cap, "daily_reads_used"),
                                      (_AI_PLATFORM_BUCKET, platform_cap, "platform_reads_used")):
                if cap <= 0 or s.execute(_RESERVE, {"b": bucket, "w": day, "cap": cap}).first() is None:
                    raise _CapReached(code)  # rolls back the person's reservation too
    except _CapReached as reached:
        return str(reached)
    return None


def _ai_reserve(uow: UnitOfWork, file_id: uuid.UUID, today) -> str | None:
    tx = uow.tx
    tx.execute(text("select pg_advisory_xact_lock(hashtextextended('ai_bill_read:' || cast(:b as text), 0))"),
               {"b": _business(uow)})
    used = tx.execute(
        text("select count(*) from imports.purchase_files where business_id = :b and ai_read_at >= :m and id <> :f"),
        {"b": _business(uow), "m": month_start(today), "f": file_id}).scalar_one()
    if used >= int(value_on(tx, "imports.purchase.ai_reads_per_month", today)):
        return "monthly_reads_used"
    uploader = str(tx.execute(text("select created_by from imports.purchase_files where id = :f and business_id = :b"),
                              {"f": file_id, "b": _business(uow)}).scalar_one())
    reached = reserve_daily_ai_read(uploader, _ai_day_start(get_clock().now()),
                                    int(value_on(tx, "imports.purchase.ai_reads_per_user_per_day", today)),
                                    int(value_on(tx, "imports.purchase.ai_reads_platform_per_day", today)))
    if reached is None:
        _set(uow, file_id, ai_read_at=get_clock().now())
    return reached


_LINE_NEEDS = ("description", "quantity", "taxable_value", "gst_rate")


def _complete(invoices) -> bool:
    """The text reading gave the whole bill: supplier, number, date, and every line's item, quantity, value and rate.
    Anything less is worth one AI read (#851), counted against the caps like any other."""
    return bool(invoices) and all(
        inv.seller_gstin and inv.doc_number and inv.doc_date and inv.lines
        and all(getattr(ln, name) for ln in inv.lines for name in _LINE_NEEDS) for inv in invoices)


_MERGED_FIELDS = ("seller_gstin", "seller_name", "doc_type", "doc_number", "doc_date", "buyer_gstin", "place_of_supply",
                  "invoice_total", "original_number")


def _merge(ai: tuple, text_read: tuple) -> tuple:
    """The AI's reading of one bill, with any document field it left blank taken from the text reading of the same
    bill, where that has it (#851). Only when both found exactly one bill; lines are the AI's, or the text's when the
    AI read none. Nothing is worked out or guessed: every value is one a reader printed off the bill."""
    if len(ai) != 1 or len(text_read) != 1:
        return ai
    a, t = ai[0], text_read[0]
    fill = {name: getattr(t, name) for name in _MERGED_FIELDS if not getattr(a, name) and getattr(t, name)}
    lines = a.lines or t.lines
    unclear = (a.unclear - set(fill)) - ({"lines"} if lines else set())
    return (replace(a, **fill, lines=lines, unclear=frozenset(unclear)),)


def _read_picture(uow: UnitOfWork, file_id: uuid.UUID, content: bytes, today, pages: int = 0):
    """The AI bill reader (#595, D-134), only when refdata switches it on and this environment configured one. It never
    rejects the file: a refusal, a file it cannot take (HEIC), a cap reached (#728) or a PDF too long for it gives the
    blank draft, as before. What it read only fills in the review screen; the business checks and confirms (D-084).
    Returns (invoices, reader id, outcome): the outcome is a fixed code saying why nothing was read, kept on the file
    and shown on the check screen (#851); None when the reader read the bill."""
    reader = get_bill_reader()
    if reader is None:
        return (), "none", "not_configured"
    # The refdata switch governs the paid reader. The demo's practice reader is free and registered only in a local
    # debug run, so it needs no switch and no cap.
    practice = getattr(reader, "practice", False)
    if not (practice or value_on(uow.tx, "imports.purchase.ai_reader_enabled", today)):
        return (), "none", "switched_off"
    media = media_of(content)
    outcome = None
    if media is None:
        outcome = "file_kind_not_read"
    elif media == "pdf" and pages > int(value_on(uow.tx, "imports.purchase.ai_max_pages", today)):
        outcome = "too_many_pages"
    elif not practice:
        outcome = _ai_reserve(uow, file_id, today)
    if outcome is None:
        try:
            result = reader.read(content, media, pdf_limits(uow.tx, today))
            if result.invoices:
                return result.invoices, reader.id, None
            outcome = "nothing_read"
        except PdfRefused as refused:
            outcome = refused.code  # a fixed code, never a value read
    audit.record(uow, "imports.purchase_ai_read_skipped", "purchase_file", file_id,
                 data={"file_id": str(file_id), "reader": reader.id, "outcome": outcome})
    return (), "none", outcome


class _Settled(Exception):
    """The file was rejected inside `process`; the caller returns it as it stands."""


def process_or_settled(uow: UnitOfWork, file_id: uuid.UUID) -> PurchaseFile:
    try:
        return process(uow, file_id)
    except _Settled:
        return get_file(uow, file_id)


def _insert_draft(uow: UnitOfWork, file_id: uuid.UUID, ordinal: int, reader_id: str, *, pages: list[int],
                  doc_type: str | None, values: dict, unclear: list[str], lines) -> None:
    draft_id = uuid7()
    uow.tx.execute(
        text("insert into imports.purchase_drafts (id, business_id, file_id, ordinal, reader_id, pages, doc_type,"
             " supplier_gstin, doc_number, doc_date, invoice_total, unclear, supplier_name, original_number)"
             " values (:i, :b, :f, :o, :r, :pg, :dt, :g, :n, :d, :t, :u, :sn, :on)"),
        {"i": draft_id, "b": _business(uow), "f": file_id, "o": ordinal, "r": reader_id, "pg": pages, "dt": doc_type,
         "sn": values.get("seller_name"), "on": _original(values.get("original_number")),
         "g": values.get("seller_gstin"), "n": values.get("doc_number"), "d": values.get("doc_date"),
         "t": values.get("invoice_total"), "u": [_FIELD_NAME.get(x, x) for x in unclear]})
    for no, line in enumerate(lines, 1):
        uow.tx.execute(
            text("insert into imports.purchase_draft_lines (id, business_id, draft_id, line_no, page, description, hsn,"
                 " quantity, unit, taxable_value, gst_rate, igst, cgst, sgst, cess, unclear)"
                 " values (:i, :b, :d, :n, :pg, :ds, :hsn, :q, :un, :tv, :gr, :ig, :cg, :sg, :ce, :u)"),
            {"i": uuid7(), "b": _business(uow), "d": draft_id, "n": no, "pg": line.page, "ds": line.description,
             "hsn": line.hsn,
             "q": line.quantity, "un": line.unit, "tv": line.taxable_value, "gr": line.gst_rate, "ig": line.igst,
             "cg": line.cgst, "sg": line.sgst, "ce": line.cess, "u": sorted(line.unclear)})


ORIGINAL_MAX = 40  # imports.purchase_drafts.original_number and the note's original_number field


def _original(number: str | None) -> str | None:
    """The original invoice number as printed, kept only when a note may record it (1 to 40 characters, as the note's
    own field takes); a longer one is left for the business to type."""
    number = (number or "").strip()
    return number if 0 < len(number) <= ORIGINAL_MAX else None


_DRAFT_COLUMNS = ("d.id, d.file_id, f.file_name, d.ordinal, d.reader_id, d.pages, d.doc_type, d.supplier_gstin,"
                  " d.doc_number, d.doc_date, d.invoice_total, d.unclear,"
                  " coalesce((select r.decision from imports.purchase_reviews r where r.draft_id = d.id"
                  " and r.business_id = d.business_id), (select 'noted' from imports.purchase_notes n"  # #890: recorded as a note
                  " where n.draft_id = d.id and n.business_id = d.business_id)) as decision, f.purpose, d.supplier_name, f.ai_outcome,"
                  " d.original_number")


def _draft(uow: UnitOfWork, row) -> Draft:
    lines = uow.tx.execute(
        text("select id, line_no, page, description, hsn, quantity, unit, taxable_value, gst_rate, igst, cgst, sgst, cess, unclear"
             " from imports.purchase_draft_lines where draft_id = :d and business_id = :b order by line_no"),
        {"d": row[0], "b": _business(uow)}).all()
    cols = dict(row._mapping)
    cols["unclear"] = list(cols["unclear"])
    matches: dict[str, ProductMatch] = {}
    if cols["purpose"] == "resale" and cols["decision"] is None:
        found = products_named(uow.tx, [r.description for r in lines if r.description])
        matches = {k: ProductMatch(*v) for k, v in found.items()}
    return Draft(**cols, lines=[DraftLine(**{**r._mapping, "unclear": list(r.unclear)},
                                          match=matches.get(fold_name(r.description or "")))
                                for r in lines])


def get_draft(uow: UnitOfWork, draft_id: uuid.UUID) -> Draft:
    row = uow.tx.execute(
        text(f"select {_DRAFT_COLUMNS} from imports.purchase_drafts d join imports.purchase_files f"
             " on f.id = d.file_id and f.business_id = d.business_id where d.id = :d and d.business_id = :b"),
        {"d": draft_id, "b": _business(uow)}).one_or_none()
    if row is None:
        raise Deny("not_found")
    return _draft(uow, row)


def list_drafts(uow: UnitOfWork, *, file_id: uuid.UUID | None, open_only: bool, limit: int, offset: int,
                purpose: str | None = None):
    rows = uow.tx.execute(
        text(f"select {_DRAFT_COLUMNS} from imports.purchase_drafts d join imports.purchase_files f"
             " on f.id = d.file_id and f.business_id = d.business_id where d.business_id = :b"
             " and (cast(:f as uuid) is null or d.file_id = :f)"
             " and (cast(:p as text) is null or f.purpose = :p)"
             " and (not :o or not exists (select 1 from imports.purchase_reviews r where r.draft_id = d.id"
             "                            and r.business_id = d.business_id)"
             "              and not exists (select 1 from imports.purchase_notes n where n.draft_id = d.id"
             "                              and n.business_id = d.business_id))"
             " order by d.created_at desc, d.id desc limit :n offset :off"),
        {"b": _business(uow), "f": file_id, "p": _purpose(purpose), "o": open_only, "n": limit + 1, "off": offset}).all()
    return [_draft(uow, r) for r in rows[:limit]], len(rows) > limit


_PLAIN_AMOUNT = re.compile(r"^[0-9]+(\.[0-9]+)?$")


def to_decimal(value: str, field: str) -> Decimal:
    """An amount sent as text, exactly: plain digits with an optional point, no exponent, sign or spaces inside."""
    text_ = (value or "").strip()
    if not _PLAIN_AMOUNT.match(text_):  # ASCII digits only: no sign, exponent, spaces, NaN or look-alike digits like "²"
        raise Invalid("amount_invalid", "Enter the amount as plain digits, like 1250.50", field=field)
    out = Decimal(text_)
    return out


def _fold(number: str) -> str:
    return "".join(number.split()).upper()


def confirm(uow: UnitOfWork, draft_id: uuid.UUID, *, supplier_gstin: str, supplier_name: str | None, doc_number: str,
            doc_date: date, invoice_total: Decimal | None, lines: list[LineIn], today: date, purpose: str = "resale",
            reverse_charge: bool = False, received_on: date | None = None) -> Confirmed:
    """Records what the business checked. The values are validated here, whatever the screen did: the GSTIN and HSN
    patterns and the line cap are refdata; a tax column is never recomputed or "fixed", only checked for shape.

    `purpose` (D-129) is the section the business confirms the bill under, whatever section it was uploaded in: "resale"
    receives every line into a product with a stock-in movement; "business_use" and "marketplace_fees" (D-226) receive
    nothing (no product, no stock) and the bill counts only for the purchase register and the GSTR-3B worksheet.

    `received_on` (#550) is when the goods or services arrived, for the last lot. Input tax credit is due only then
    (s.16(2)(b)), so the GSTR-3B worksheet counts the bill in that month. None means on the bill date."""
    purpose = _purpose(purpose) or "resale"
    if not isinstance(reverse_charge, bool):
        raise Invalid("reverse_charge_invalid", "Say whether this bill is under reverse charge", field="reverse_charge")
    draft = get_draft(uow, draft_id)
    get_file(uow, draft.file_id, lock=True)  # serialises two confirms of one file's drafts (the drafts take no lock)
    if get_draft(uow, draft_id).decision is not None:
        raise Conflict("purchase_already_reviewed", "This invoice has already been confirmed or discarded")
    tx = uow.tx
    found = check_gstin(supplier_gstin or "", own=False)  # the shape and check character, never "registered"
    if not found.ok:
        raise Invalid("supplier_gstin_invalid", gstin_message(found.errors[0], supplier_gstin or ""),
                      field="supplier_gstin")
    supplier_gstin = found.normalised
    number = (doc_number or "").strip()
    if not number or len(number) > 40 or not number.isprintable():
        raise Invalid("doc_number_invalid", "Give the invoice number as printed", field="doc_number")
    if doc_date > today:
        raise Invalid("doc_date_in_future", "The invoice date can't be in the future", field="doc_date")
    if received_on == doc_date:
        received_on = None
    if received_on is not None and received_on < doc_date:
        raise Invalid("received_on_before_bill", "The goods can't arrive before the bill date", field="received_on")
    if received_on is not None and received_on > today:
        raise Invalid("received_on_in_future", "The date the goods arrived can't be in the future", field="received_on")
    name = (supplier_name or "").strip() or None
    if name is not None and (len(name) > 120 or not name.isprintable()):
        raise Invalid("supplier_name_invalid", "The supplier's name is too long", field="supplier_name")
    if invoice_total is not None and invoice_total < 0:
        raise Invalid("invoice_total_invalid", "The invoice total can't be negative", field="invoice_total")
    most = int(value_on(tx, "imports.purchase.max_lines", today))
    if not lines or len(lines) > most:
        raise Invalid("lines_invalid", f"An invoice needs between 1 and {most} lines", field="lines")
    own = {ln.id for ln in draft.lines}
    taken: set[uuid.UUID] = set()
    hsn_ok = value_on(tx, "hsn.pattern", today)
    max_rate = Decimal(value_on(tx, "imports.purchase.max_gst_rate", today))
    for i, ln in enumerate(lines):
        _check_line(ln, i, own, taken, hsn_ok, max_rate, purpose)
    key = _fold(number)
    fy = fy_of(doc_date)
    if _already_confirmed(tx, _business(uow), supplier_gstin, fy, key):
        raise Conflict("purchase_already_confirmed", "You have already confirmed this invoice from this supplier")
    warnings = _warnings(uow, lines, doc_date, tx)
    review_id = uuid7()
    try:
        with tx.begin_nested():  # two confirms of one invoice from different files can pass the check together
            tx.execute(
                text("insert into imports.purchase_reviews (id, business_id, draft_id, decision, supplier_gstin,"
                     " supplier_name, doc_number, doc_key, fy, doc_date, invoice_total, created_by, purpose, reverse_charge,"
                     " received_on) values (:i, :b, :d, 'confirmed', :g, :sn, :n, :k, :fy, :dd, :t, :me, :pu, :rc, :ro)"),
                {"i": review_id, "b": _business(uow), "d": draft_id, "g": supplier_gstin, "sn": name, "n": number,
                 "k": key, "fy": fy, "dd": doc_date, "t": invoice_total, "me": uow.principal.user_id, "pu": purpose,
                 "rc": reverse_charge, "ro": received_on})
    except IntegrityError as exc:
        if "purchase_reviews_one_confirmed" not in str(exc.orig):
            raise
        raise Conflict("purchase_already_confirmed",
                       "You have already confirmed this invoice from this supplier") from exc
    received = []
    for no, ln in enumerate(lines, 1):
        line_id = uuid7()
        got = None  # a business-use line is recorded only: no product, no stock (D-129)
        if purpose == "resale":
            try:
                got = _receive(uow, review_id, line_id, ln, doc_date)
            except (Invalid, Conflict) as exc:
                # The catalog names its own field ("code"); say which line it is on, so the screen puts the message
                # under that line's field instead of a bare "That didn't work" (#524).
                if exc.field and not exc.field.startswith("lines."):
                    exc.field = f"lines.{no - 1}.{exc.field}"
                raise
            received.append((no, got.product_id, got.created_product, got.price_needed))
        tx.execute(
            text("insert into imports.purchase_review_lines (id, business_id, review_id, line_no, draft_line_id,"
                 " product_id, created_product, product_name, hsn, unit, quantity, taxable_value, gst_rate, igst, cgst,"
                 " sgst, cess, purpose) values (:i, :b, :r, :n, :dl, :p, :cp, :pn, :h, :u, :q, :tv, :gr, :ig, :cg, :sg, :ce,"
                 " :pu)"),
            {"i": line_id, "b": _business(uow), "r": review_id, "n": no, "dl": ln.draft_line_id,
             "p": None if got is None else got.product_id, "cp": got is not None and got.created_product,
             "pn": ln.product_name.strip(),
             "h": ln.hsn, "pu": purpose,
             "u": ln.unit, "q": ln.quantity, "tv": ln.taxable_value, "gr": ln.gst_rate, "ig": ln.igst,
             "cg": ln.cgst, "sg": ln.sgst, "ce": ln.cess})
    audit.record(uow, "imports.purchase_confirmed", "purchase_review", review_id,
                 data={"review_id": str(review_id), "draft_id": str(draft_id), "lines": len(lines), "purpose": purpose,
                       "reverse_charge": reverse_charge})
    tax = sum((ln.igst + ln.cgst + ln.sgst + ln.cess for ln in lines), Decimal())
    return Confirmed(review_id, draft_id, supplier_gstin, name, number, doc_date, invoice_total, len(lines),
                     get_clock().now(), tuple(received), tuple(warnings), purpose, reverse_charge, tax, received_on)


def already_confirmed(uow: UnitOfWork, *, supplier_gstin: str, doc_number: str, doc_date: date) -> bool:
    """For the review screen (#645): has this business already confirmed this supplier's invoice? The same rule as the
    confirm (supplier GSTIN, financial year, number with spaces and case folded). Only a hint: the confirm still refuses.
    A GSTIN or number the confirm would refuse anyway answers False, since the confirm reports those itself."""
    found = check_gstin(supplier_gstin or "", own=False)
    number = (doc_number or "").strip()
    if not found.ok or not number:
        return False
    return _already_confirmed(uow.tx, _business(uow), found.normalised, fy_of(doc_date), _fold(number))


def duplicates(uow: UnitOfWork, drafts: list[Draft]) -> set[uuid.UUID]:
    """The open drafts whose bill, as read, is already confirmed (#951): the list says so before the seller opens one."""
    out = set()
    for d in drafts:
        if d.decision is not None or not (d.supplier_gstin and d.doc_number and d.doc_date):
            continue
        try:
            on = datetime.strptime(d.doc_date, "%d-%m-%Y").date()
        except ValueError:
            continue  # not a date as read: the review screen asks for it, and checks again
        if already_confirmed(uow, supplier_gstin=d.supplier_gstin, doc_number=d.doc_number, doc_date=on):
            out.add(d.id)
    return out


def _already_confirmed(tx, business_id: uuid.UUID, gstin: str, fy: str, key: str) -> bool:
    return tx.execute(text("select 1 from imports.purchase_reviews where business_id = :b and decision = 'confirmed'"
                           " and supplier_gstin = :g and fy = :fy and doc_key = :k"),
                      {"b": business_id, "g": gstin, "fy": fy, "k": key}).first() is not None


def _warnings(uow: UnitOfWork, lines: list[LineIn], doc_date: date, tx) -> list[tuple[int, str]]:
    """Non-blocking: a tax column that does not match taxable value times rate (nothing is recomputed or fixed), and a unit
    that differs from the unit of the existing product the line is received into."""
    today = get_clock().today()
    tolerance = Decimal(value_on(tx, "imports.purchase.tax_tolerance", today))
    out: list[tuple[int, str]] = []
    for no, ln in enumerate(lines, 1):
        expected = ln.taxable_value * ln.gst_rate / 100
        if abs(expected - (ln.igst + ln.cgst + ln.sgst)) > tolerance:
            out.append((no, "tax_differs_from_rate"))
        if ln.product_id is not None and ln.unit is not None:
            have = product_for_line(tx, ln.product_id, doc_date).uqc
            if have.strip().upper() != ln.unit.strip().upper():
                out.append((no, "unit_differs_from_product"))
    return out


def _unit_cost(ln: LineIn) -> Decimal | None:
    """Per 1 quantity, excluding GST, kept only when it is exact to two places: nothing is rounded for the ledger."""
    cost = ln.taxable_value / ln.quantity
    return cost if cost == cost.quantize(Decimal("0.01")) else None


def _receive(uow: UnitOfWork, review_id: uuid.UUID, line_id: uuid.UUID, ln: LineIn, received_on: date):
    """One confirmed line becomes stock, in this transaction: a new catalog item (its code, UQC and tax category are the
    business's, checked by the catalog) or an existing one, and a stock-in movement once per line."""
    item = ln.new_item
    if item is not None:  # the name and HSN are the ones confirmed on this line
        item = NewCatalogItem(code=item.code, name=ln.product_name.strip(), uqc=item.uqc, hsn=ln.hsn,
                              tax_category=item.tax_category, gst_rate=item.gst_rate,
                              rate_valid_from=item.rate_valid_from, has_cess=item.has_cess)
    return receive_confirmed_purchase_line(
        uow, ConfirmedPurchaseLine(source_id=review_id, source_line_id=line_id, quantity=ln.quantity,
                                   received_on=received_on, product_id=ln.product_id, new_item=item,
                                   unit_cost=_unit_cost(ln)), today=get_clock().today())


def _check_line(ln: LineIn, i: int, own: set, taken: set, hsn_ok, max_rate: Decimal, purpose: str = "resale") -> None:
    where = f"lines.{i}"
    stock = purpose == "resale"
    name = (ln.product_name or "").strip()
    if not name or len(name) > 120 or not name.isprintable():
        raise Invalid("product_name_invalid", "Give each line's product name" if stock else "Say what each line is",
                      field=f"{where}.product_name")
    if (stock or ln.hsn is not None) and not hsn_ok.match(ln.hsn or ""):
        raise Invalid("hsn_invalid", "Check the HSN code" if stock else "Check the HSN or SAC code, or leave it blank",
                      field=f"{where}.hsn")
    if ln.unit is not None and (not ln.unit.strip() or len(ln.unit) > 40 or not ln.unit.isprintable()):
        raise Invalid("unit_invalid", "Check the unit", field=f"{where}.unit")
    if (stock or ln.quantity is not None) and not _positive(ln.quantity):
        raise Invalid("quantity_invalid", "The quantity must be more than zero", field=f"{where}.quantity")
    for field in ("taxable_value", "gst_rate", "igst", "cgst", "sgst", "cess"):
        v = getattr(ln, field)
        if not isinstance(v, Decimal) or not v.is_finite() or v < 0:
            raise Invalid(f"{field}_invalid", "Amounts can't be negative", field=f"{where}.{field}")
    if ln.gst_rate > max_rate:
        raise Invalid("gst_rate_invalid", "The GST rate can't be more than 100%", field=f"{where}.gst_rate")
    if ln.igst and (ln.cgst or ln.sgst):
        raise Invalid("tax_split_invalid", "A line has IGST, or CGST and SGST, not both", field=f"{where}.igst")
    if not stock and (ln.product_id is not None or ln.new_item is not None):
        raise Invalid("business_use_has_no_product", "A setup, business-use or marketplace-fee bill adds no products. Move it to goods"
                      " you'll sell to add products", field=f"{where}.product_id")
    if stock and (ln.product_id is None) == (ln.new_item is None):
        raise Invalid("product_or_new_item", "Choose an existing product or give the new product's details",
                      field=f"{where}.product_id")
    if ln.draft_line_id is not None:
        if ln.draft_line_id not in own or ln.draft_line_id in taken:
            raise Invalid("draft_line_invalid", "That line is not on this invoice", field=f"{where}.draft_line_id")
        taken.add(ln.draft_line_id)


def _positive(v) -> bool:
    return isinstance(v, Decimal) and v.is_finite() and v > 0


def discard(uow: UnitOfWork, draft_id: uuid.UUID) -> Draft:
    draft = get_draft(uow, draft_id)
    get_file(uow, draft.file_id, lock=True)
    if get_draft(uow, draft_id).decision is not None:
        raise Conflict("purchase_already_reviewed", "This invoice has already been confirmed or discarded")
    review_id = uuid7()
    uow.tx.execute(
        text("insert into imports.purchase_reviews (id, business_id, draft_id, decision, created_by)"
             " values (:i, :b, :d, 'discarded', :me)"),
        {"i": review_id, "b": _business(uow), "d": draft_id, "me": uow.principal.user_id})
    audit.record(uow, "imports.purchase_discarded", "purchase_review", review_id,
                 data={"review_id": str(review_id), "draft_id": str(draft_id)})
    return get_draft(uow, draft_id)


_CONFIRMED_SQL = (
    "select r.id, r.draft_id, r.supplier_gstin, r.supplier_name, r.doc_number, r.doc_date, r.invoice_total,"
    " t.n, r.created_at, r.purpose, r.reverse_charge, t.tax, r.received_on"
    " from imports.purchase_reviews r cross join lateral (select count(*) as n,"
    "  coalesce(sum(l.igst + l.cgst + l.sgst + l.cess), 0) as tax from imports.purchase_review_lines l"
    "  where l.review_id = r.id and l.business_id = r.business_id) t"
    " where r.business_id = :b and r.decision = 'confirmed'")


def _confirmed(row) -> Confirmed:
    *head, purpose_, reverse_charge, tax_total, received_on = row
    return Confirmed(*head, purpose=purpose_, reverse_charge=reverse_charge, tax_total=tax_total,
                     received_on=received_on)


_CONFIRMED_SORTS = {"number": "lower(r.doc_number)", "date": "r.doc_date", "tax": "t.tax"}  # #796


def list_confirmed(uow: UnitOfWork, limit: int, offset: int, purpose: str | None = None,
                   sort: str | None = None) -> tuple[list[Confirmed], bool]:
    rows = uow.tx.execute(
        text(_CONFIRMED_SQL + " and (cast(:p as text) is null or r.purpose = :p)"
             f" order by {order_by(sort, _CONFIRMED_SORTS, 'r.doc_date desc, r.id desc')} limit :n offset :o"),
        {"b": _business(uow), "p": _purpose(purpose), "n": limit + 1, "o": offset}).all()
    return [_confirmed(r) for r in rows[:limit]], len(rows) > limit


def get_confirmed(uow: UnitOfWork, review_id: uuid.UUID) -> Confirmed:
    row = uow.tx.execute(text(_CONFIRMED_SQL + " and r.id = :r"), {"b": _business(uow), "r": review_id}).one_or_none()
    if row is None:
        raise Deny("not_found")  # unknown, discarded, or another business's bill
    return _confirmed(row)
