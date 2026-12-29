"""Purchase invoice routes (R2-M2) under /api/v1/b/{business_id}.

A file goes to the object store on a presigned POST, `complete` queues the read, the client polls the job and then
lists the file's drafts. The business confirms a draft with the values it checked, or discards it. Each file, and each
confirmed bill, is in one of two sections (D-129): goods the business will sell (lines become products and stock) or setup and
business use (recorded for the purchase register and the GSTR-3B worksheet only). Same permissions as
the other uploads: owner and admin upload and confirm (`uploads.create`), the CA also reads (`uploads.view`). Nothing
here reaches the catalog or stock. Refusals are 404 (LLD-0).
"""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi import status as http
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from platform_common import jobs, storage
from platform_common.clock import Clock, get_clock
from platform_common.errors import Conflict
from platform_common.idempotency import run_once
from platform_common.paging import PageParams, page_params
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, parse_id

from app.modules.catalog.interface import code_in_use

from . import jobs as import_jobs
from . import purchase_notes, purchases
from .purchases import to_decimal

router = APIRouter(tags=["purchases"])
CREATE = [Depends(require(Permission.UPLOADS_CREATE))]
VIEW = [Depends(require(Permission.UPLOADS_VIEW))]
Amount = Annotated[str, Field(max_length=24)]  # a decimal string, parsed and checked by purchases.to_decimal
# D-129: goods the business will sell, or setup and business use; D-226: a marketplace's own fee invoices
Purpose = Literal["resale", "business_use", "marketplace_fees"]


class PurchaseFileStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: Annotated[str, Field(max_length=purchases.MAX_FILE_NAME)]
    size_bytes: StrictInt
    purpose: Purpose = "resale"  # the section it is uploaded under


class PurchasePresignedPostOut(BaseModel):
    url: str
    fields: dict[str, str]
    expires_at: datetime


class PurchaseFileStartOut(BaseModel):
    file_id: str
    upload: PurchasePresignedPostOut


class PurchaseFileMovedOut(BaseModel):
    file_id: str
    job_id: str
    purpose: Purpose  # the section it is in


class PurchaseJobRef(BaseModel):
    job_id: str


class PurchaseFileOut(BaseModel):
    id: str
    file_name: str
    size_bytes: int
    kind: Literal["pdf", "image"]
    status: Literal["pending", "received", "read", "rejected"]
    reject_reason: str | None
    reject_message: str | None
    created_at: datetime
    purpose: Purpose


class PurchaseFilesOut(BaseModel):
    files: list[PurchaseFileOut]
    has_more: bool


def _file_out(f: purchases.PurchaseFile) -> PurchaseFileOut:
    return PurchaseFileOut(id=str(f.id), file_name=f.file_name, size_bytes=f.size_bytes, kind=f.kind, status=f.status,
                   reject_reason=f.reject_reason, reject_message=f.reject_message, created_at=f.created_at,
                   purpose=f.purpose)


class PurchaseFromUploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    purpose: Purpose | None = None  # None: Marketplace fees for a marketplace's fee bill (D-226), else business use


@router.post("/b/{business_id}/purchase-files", status_code=http.HTTP_201_CREATED, response_model=PurchaseFileStartOut,
             dependencies=CREATE)
def start_file(body: PurchaseFileStartIn, request: Request, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)],
               idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """A purchase file and a presigned POST for exactly its key, type and declared size."""
    today = clock.today()

    def start():
        return {"file_id": str(purchases.start(uow, body.file_name, body.size_bytes, today, body.purpose).id)}

    done = run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload=body.model_dump(mode="json"), operation=start)
    f = purchases.get_file(uow, parse_id(done["file_id"]))
    if f.status != "pending":
        raise Conflict("upload_already_started", "This upload has already moved on. Start a new one")
    post = storage.get_store().presign_post(uow.principal.business_id, f.s3_key, max_bytes=f.size_bytes,
                                           content_type=purchases.content_type_for(f.file_name))
    return PurchaseFileStartOut(file_id=str(f.id), upload=PurchasePresignedPostOut(url=post.url, fields=post.fields,
                                                                  expires_at=post.expires_at))


@router.post("/b/{business_id}/purchase-files/{file_id}/complete", status_code=http.HTTP_202_ACCEPTED,
             response_model=PurchaseJobRef, dependencies=CREATE)
def complete_file(file_id: str, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """The upload finished: check it is there, then queue the read. Calling it again returns the same job."""
    f = purchases.received(uow, parse_id(file_id), clock.today())
    return PurchaseJobRef(job_id=str(jobs.create(uow, import_jobs.PURCHASE_PARSE, natural_key=str(f.id))))


@router.post("/b/{business_id}/uploads/{upload_id}/to-purchases", status_code=http.HTTP_202_ACCEPTED,
             response_model=PurchaseFileMovedOut, dependencies=CREATE)
def upload_to_purchases(upload_id: str, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)],
                        body: PurchaseFromUploadIn | None = None):
    """A bill uploaded on the sales screen (#905), added to Purchases and queued to read: under the section told
    (#946), or, when none is, under Marketplace fees for a marketplace's fee bill and Setup and business use for any other.
    Calling it again returns the same purchase file and job."""
    f = purchases.from_upload(uow, parse_id(upload_id), clock.today(),
                              body.purpose if body else None)
    job = jobs.create(uow, import_jobs.PURCHASE_PARSE, natural_key=str(f.id))
    return PurchaseFileMovedOut(file_id=str(f.id), job_id=str(job), purpose=f.purpose)


class PurchaseFilesMoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_ids: list[Annotated[str, Field(max_length=64)]] = Field(min_length=1, max_length=100)  # one list page at most
    purpose: Purpose


@router.post("/b/{business_id}/purchase-files/move", response_model=PurchaseFilesOut, dependencies=CREATE)
def move_files(body: PurchaseFilesMoveIn, uow: BusinessUoW):
    """Moves bills not confirmed yet to the other section (#954): all of them, or none and the reason."""
    moved = purchases.move(uow, [parse_id(i) for i in body.file_ids], body.purpose)
    return PurchaseFilesOut(files=[_file_out(f) for f in moved], has_more=False)


@router.get("/b/{business_id}/purchase-files", response_model=PurchaseFilesOut, dependencies=VIEW)
def list_files(uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)], purpose: Purpose | None = None):
    found, more = purchases.list_files(uow, page.limit, page.offset, purpose)
    return PurchaseFilesOut(files=[_file_out(f) for f in found], has_more=more)


@router.get("/b/{business_id}/purchase-files/{file_id}", response_model=PurchaseFileOut, dependencies=VIEW)
def get_file(file_id: str, uow: BusinessUoW):
    return _file_out(purchases.get_file(uow, parse_id(file_id)))


class PurchaseProductMatchOut(BaseModel):
    product_id: str
    code: str
    name: str


class PurchaseDraftLineOut(BaseModel):
    id: str
    line_no: int
    page: int
    description: str | None  # the item as read, offered as the product name to check (D-108); null if not read
    hsn: str | None
    quantity: str | None
    unit: str | None
    taxable_value: str | None
    gst_rate: str | None
    igst: str | None
    cgst: str | None
    sgst: str | None
    cess: str | None
    unclear: list[str]  # field names only, so the screen marks what to check
    match: PurchaseProductMatchOut | None = None  # the one active product with this name; a suggestion to check


class PurchaseDraftOut(BaseModel):
    id: str
    file_id: str
    file_name: str
    ordinal: int
    # "pdf_text_v1"; "ai_bedrock_v1" (AI read a photo or scan, #595) or "ai_practice_v1" (the local demo's practice
    # reading); or "none" when nothing could be read and the business types it in
    reader: str
    pages: list[int]
    doc_type: str | None
    supplier_gstin: str | None
    supplier_name: str | None = None  # as read off the bill (AI, or the "for <supplier>" line #851), to check
    doc_number: str | None
    doc_date: str | None  # as read, DD-MM-YYYY
    invoice_total: str | None
    unclear: list[str]
    lines: list[PurchaseDraftLineOut]
    decision: Literal["confirmed", "discarded", "noted"] | None  # "noted": recorded as a supplier note (#890)
    purpose: Purpose  # the section the file was uploaded under
    already_confirmed: bool = False  # #951: in the list only: this supplier's bill is confirmed already
    # Why the AI reader did not fill this in (#851), a fixed code: "switched_off", "not_configured", "file_kind_not_read"
    # (HEIC), "too_many_pages", a cap ("monthly_reads_used", "daily_reads_used", "platform_reads_used"), "nothing_read",
    # or a "pdf_paid_reader_*" code (denied, model_refused, throttled, unavailable, reply_unusable, failed). None when
    # the AI read it or was not needed.
    ai_outcome: str | None = None
    # D-226: in the list only: "marketplace_fees" when the supplier is a marketplace on the fee list and the file is in
    # another section, so the page can suggest moving it. Never set for a decided bill. A suggestion only.
    suggested_purpose: Literal["marketplace_fees"] | None = None
    original_number: str | None = None  # #965: a note's original invoice number as read, to fill in on the check screen


class PurchaseDraftsOut(BaseModel):
    drafts: list[PurchaseDraftOut]
    has_more: bool


def _draft_out(d: purchases.Draft, already_confirmed: bool = False, fee: bool = False) -> PurchaseDraftOut:
    return PurchaseDraftOut(
        suggested_purpose="marketplace_fees" if fee and d.decision is None and d.purpose != "marketplace_fees" else None,
        id=str(d.id), file_id=str(d.file_id), file_name=d.file_name, ordinal=d.ordinal, reader=d.reader_id,
        pages=d.pages, doc_type=d.doc_type, supplier_gstin=d.supplier_gstin, supplier_name=d.supplier_name,
        doc_number=d.doc_number,
        doc_date=d.doc_date, invoice_total=d.invoice_total, unclear=d.unclear, decision=d.decision, purpose=d.purpose,
        ai_outcome=d.ai_outcome, already_confirmed=already_confirmed, original_number=d.original_number,
        lines=[PurchaseDraftLineOut(**{**ln.__dict__, "id": str(ln.id), "match": None if ln.match is None else
                                       PurchaseProductMatchOut(product_id=str(ln.match.product_id), code=ln.match.code,
                                                               name=ln.match.name)}) for ln in d.lines])


@router.get("/b/{business_id}/purchase-drafts", response_model=PurchaseDraftsOut, dependencies=VIEW)
def list_drafts(uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)],
                clock: Annotated[Clock, Depends(get_clock)], file_id: Annotated[str | None, Query(max_length=64)] = None,
                open_only: bool = False, purpose: Purpose | None = None):
    found, more = purchases.list_drafts(uow, file_id=None if file_id is None else parse_id(file_id),
                                        open_only=open_only, limit=page.limit, offset=page.offset, purpose=purpose)
    again = purchases.duplicates(uow, found)
    pans = purchases.fee_pans(uow.tx, clock.today())
    return PurchaseDraftsOut(drafts=[_draft_out(d, d.id in again, purchases.is_marketplace_fee(d.supplier_gstin, pans))
                                     for d in found], has_more=more)


@router.get("/b/{business_id}/purchase-drafts/{draft_id}", response_model=PurchaseDraftOut, dependencies=VIEW)
def get_draft(draft_id: str, uow: BusinessUoW):
    return _draft_out(purchases.get_draft(uow, parse_id(draft_id)))


class PurchaseNewItemIn(BaseModel):
    """A product to create from a line. The name and HSN are the line's own; the rate is the business's to confirm."""

    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(max_length=40)]
    uqc: Annotated[str, Field(max_length=8)]
    tax_category: Literal["taxable", "exempt", "nil_rated", "non_gst"]
    gst_rate: Annotated[str | None, Field(max_length=24)] = None  # required when taxable
    rate_valid_from: date | None = None  # required with gst_rate
    has_cess: bool = False


class PurchaseLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    draft_line_id: Annotated[str | None, Field(max_length=64)] = None  # the read line this one came from; null for a line typed in
    product_id: Annotated[str | None, Field(max_length=64)] = None  # an existing catalog product, or `new_item`: exactly one of the two
    new_item: PurchaseNewItemIn | None = None
    product_name: Annotated[str, Field(max_length=120)]  # for business use, what the line is
    hsn: Annotated[str | None, Field(max_length=8)] = None  # required for goods to sell; HSN or SAC, optional, for business use
    quantity: Amount | None = None  # required for goods to sell; optional for business use
    unit: Annotated[str | None, Field(max_length=40)] = None
    taxable_value: Amount
    gst_rate: Amount
    igst: Amount = "0"
    cgst: Amount = "0"
    sgst: Amount = "0"
    cess: Amount = "0"


class PurchaseConfirmIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    supplier_gstin: Annotated[str, Field(max_length=40)]
    supplier_name: Annotated[str | None, Field(max_length=120)] = None
    doc_number: Annotated[str, Field(max_length=40)]
    doc_date: date
    invoice_total: Amount | None = None
    # An outer guard on the body (#739); the real cap is refdata imports.purchase.max_lines (300), checked with words.
    lines: Annotated[list[PurchaseLineIn], Field(max_length=1000)]
    purpose: Purpose = "resale"  # the section the bill is confirmed under; business_use adds no product or stock
    reverse_charge: bool = False  # the buyer pays the tax; kept out of the GSTR-3B 4(A)(5) total
    received_on: date | None = None  # when the goods arrived, if later than the bill: the credit's month (#550)


class PurchaseReceivedOut(BaseModel):
    line_no: int
    product_id: str
    created_product: bool
    price_needed: bool  # the selling price per 1 qty is still to be set (R2-M3)


class PurchaseWarningOut(BaseModel):
    line_no: int
    code: Literal["tax_differs_from_rate", "unit_differs_from_product"]


class PurchaseConfirmedOut(BaseModel):
    review_id: str
    draft_id: str
    supplier_gstin: str
    supplier_name: str | None
    doc_number: str
    doc_date: date
    invoice_total: str | None
    line_count: int
    created_at: datetime
    received: list[PurchaseReceivedOut] = []
    warnings: list[PurchaseWarningOut] = []
    purpose: Purpose = "resale"
    reverse_charge: bool = False
    tax_total: str = "0"  # IGST + CGST + SGST + cess, as confirmed
    received_on: date | None = None  # null: the goods arrived on the bill date


class PurchaseConfirmedListOut(BaseModel):
    invoices: list[PurchaseConfirmedOut]
    has_more: bool


def _confirmed_out(c: purchases.Confirmed) -> PurchaseConfirmedOut:
    return PurchaseConfirmedOut(review_id=str(c.review_id), draft_id=str(c.draft_id), supplier_gstin=c.supplier_gstin,
                        supplier_name=c.supplier_name, doc_number=c.doc_number, doc_date=c.doc_date,
                        invoice_total=None if c.invoice_total is None else str(c.invoice_total), line_count=c.line_count,
                        created_at=c.created_at,
                        received=[PurchaseReceivedOut(line_no=n, product_id=str(p), created_product=cp, price_needed=pn)
                                  for n, p, cp, pn in c.received],
                        warnings=[PurchaseWarningOut(line_no=n, code=code) for n, code in c.warnings],
                        purpose=c.purpose, reverse_charge=c.reverse_charge, tax_total=str(c.tax_total),
                        received_on=c.received_on)


@router.post("/b/{business_id}/purchase-drafts/{draft_id}/confirm", status_code=http.HTTP_201_CREATED,
             response_model=PurchaseConfirmedOut, dependencies=CREATE)
def confirm_draft(draft_id: str, body: PurchaseConfirmIn, uow: BusinessUoW, request: Request,
                  clock: Annotated[Clock, Depends(get_clock)],
                  idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """The business confirms the invoice with the values it checked on the review screen. Once; a second call is a
    conflict, not a second invoice. With an Idempotency-Key, a retry of the same request returns the first answer."""
    if idempotency_key is None:
        return _confirm(uow, draft_id, body, clock)
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"draft": draft_id, **body.model_dump(mode="json")},
                    operation=lambda: _confirm(uow, draft_id, body, clock).model_dump(mode="json"))


def _confirm(uow, draft_id: str, body: PurchaseConfirmIn, clock: Clock) -> PurchaseConfirmedOut:
    lines = [purchases.LineIn(
        draft_line_id=None if ln.draft_line_id is None else parse_id(ln.draft_line_id),
        product_id=None if ln.product_id is None else parse_id(ln.product_id),
        new_item=None if ln.new_item is None else purchases.ItemIn(**ln.new_item.model_dump()), product_name=ln.product_name,
        hsn=None if ln.hsn is None or not ln.hsn.strip() else ln.hsn.strip(),
        quantity=None if ln.quantity is None else to_decimal(ln.quantity, f"lines.{i}.quantity"),
        unit=ln.unit, taxable_value=to_decimal(ln.taxable_value, f"lines.{i}.taxable_value"),
        gst_rate=to_decimal(ln.gst_rate, f"lines.{i}.gst_rate"), igst=to_decimal(ln.igst, f"lines.{i}.igst"),
        cgst=to_decimal(ln.cgst, f"lines.{i}.cgst"), sgst=to_decimal(ln.sgst, f"lines.{i}.sgst"),
        cess=to_decimal(ln.cess, f"lines.{i}.cess")) for i, ln in enumerate(body.lines)]
    done = purchases.confirm(uow, parse_id(draft_id), supplier_gstin=body.supplier_gstin,
                             supplier_name=body.supplier_name, doc_number=body.doc_number, doc_date=body.doc_date,
                             invoice_total=None if body.invoice_total is None else to_decimal(body.invoice_total, "invoice_total"),
                             lines=lines, today=clock.today(), purpose=body.purpose, reverse_charge=body.reverse_charge,
                             received_on=body.received_on)
    return _confirmed_out(done)


@router.post("/b/{business_id}/purchase-drafts/{draft_id}/discard", response_model=PurchaseDraftOut, dependencies=CREATE)
def discard_draft(draft_id: str, uow: BusinessUoW, request: Request,
                  idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    if idempotency_key is None:
        return _draft_out(purchases.discard(uow, parse_id(draft_id)))
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"draft": draft_id},
                    operation=lambda: _draft_out(purchases.discard(uow, parse_id(draft_id))).model_dump(mode="json"))


@router.get("/b/{business_id}/purchase-invoices", response_model=PurchaseConfirmedListOut, dependencies=VIEW)
def list_purchase_invoices(uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)],
                           purpose: Purpose | None = None,
                           sort: Literal["number", "-number", "date", "-date", "tax", "-tax"] | None = None):
    """Confirmed bills, newest bill date first or by one column over the whole list (`-` for descending, #796)."""
    found, more = purchases.list_confirmed(uow, page.limit, page.offset, purpose, sort)
    return PurchaseConfirmedListOut(invoices=[_confirmed_out(c) for c in found], has_more=more)


@router.get("/b/{business_id}/purchase-invoices/{review_id}", response_model=PurchaseConfirmedOut, dependencies=VIEW)
def get_purchase_invoice(review_id: str, uow: BusinessUoW):
    return _confirmed_out(purchases.get_confirmed(uow, parse_id(review_id)))


NoteKind = Literal["credit", "debit"]


class PurchaseNoteIn(BaseModel):
    """A supplier's credit or debit note against a confirmed bill (#551). Amounts are what the note says."""
    model_config = ConfigDict(extra="forbid")

    kind: NoteKind
    note_number: Annotated[str, Field(max_length=40)]
    note_date: date
    taxable_value: Amount = "0"
    igst: Amount = "0"
    cgst: Amount = "0"
    sgst: Amount = "0"
    cess: Amount = "0"


class PurchaseNoteOut(BaseModel):
    id: str
    review_id: str | None  # the bill it is on; None when its bill is not in Kartaa (#890)
    kind: NoteKind
    note_number: str
    note_date: date
    taxable_value: str
    igst: str
    cgst: str
    sgst: str
    cess: str
    tax_total: str  # IGST + CGST + SGST + cess on the note
    created_at: datetime
    supplier_gstin: str
    supplier_name: str | None
    doc_number: str | None  # the bill's number, or the original invoice the note names
    doc_date: date | None
    purpose: Purpose | None
    reverse_charge: bool | None
    draft_id: str | None  # the uploaded file's draft it was recorded from


class PurchaseNoteWithoutBillIn(BaseModel):
    """A supplier's credit or debit note whose bill is not in Kartaa (#890), or an uploaded note file recorded as one.
    If `original_number` is one confirmed bill from this supplier, the note goes on that bill instead."""
    model_config = ConfigDict(extra="forbid")

    kind: NoteKind
    supplier_gstin: Annotated[str, Field(max_length=40)]
    supplier_name: Annotated[str | None, Field(max_length=120)] = None
    note_number: Annotated[str, Field(max_length=40)]
    note_date: date
    original_number: Annotated[str | None, Field(max_length=40)] = None
    original_date: date | None = None
    purpose: Purpose
    reverse_charge: bool = False
    taxable_value: Amount = "0"
    igst: Amount = "0"
    cgst: Amount = "0"
    sgst: Amount = "0"
    cess: Amount = "0"


class PurchaseNotesPageOut(BaseModel):
    notes: list[PurchaseNoteOut]
    has_more: bool


class PurchaseNotesOut(BaseModel):
    notes: list[PurchaseNoteOut]


def _note_out(n: purchase_notes.Note) -> PurchaseNoteOut:
    return PurchaseNoteOut(id=str(n.id), review_id=None if n.review_id is None else str(n.review_id), kind=n.kind,
                           note_number=n.note_number,
                           note_date=n.note_date, taxable_value=str(n.taxable_value), igst=str(n.igst), cgst=str(n.cgst),
                           sgst=str(n.sgst), cess=str(n.cess), tax_total=str(n.igst + n.cgst + n.sgst + n.cess),
                           created_at=n.created_at, supplier_gstin=n.supplier_gstin, supplier_name=n.supplier_name,
                           doc_number=n.doc_number, doc_date=n.doc_date, purpose=n.purpose,
                           reverse_charge=n.reverse_charge, draft_id=None if n.draft_id is None else str(n.draft_id))


def _note_fields(body: PurchaseNoteWithoutBillIn, today: date) -> dict:
    return {"kind": body.kind, "supplier_gstin": body.supplier_gstin, "supplier_name": body.supplier_name,
            "note_number": body.note_number, "note_date": body.note_date, "original_number": body.original_number,
            "original_date": body.original_date, "purpose": body.purpose, "reverse_charge": body.reverse_charge,
            "amounts": {name: to_decimal(getattr(body, name), name) for name in purchase_notes.AMOUNTS}, "today": today}


def _once(uow, request: Request, key: str | None, payload: dict, make):
    if key is None:
        return make()
    return run_once(uow.tx, uow.principal.business_id, key, method=request.method, route=request.scope["route"].path,
                    payload=payload, operation=lambda: make().model_dump(mode="json"))


@router.get("/b/{business_id}/purchase-notes", response_model=PurchaseNotesPageOut, dependencies=VIEW)
def list_all_purchase_notes(uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)]):
    """Every supplier credit and debit note, on a bill or not (#890), latest note date first."""
    found, more = purchase_notes.list_all(uow, page.limit, page.offset)
    return PurchaseNotesPageOut(notes=[_note_out(n) for n in found], has_more=more)


@router.post("/b/{business_id}/purchase-notes", status_code=http.HTTP_201_CREATED, response_model=PurchaseNoteOut,
             dependencies=CREATE)
def add_purchase_note_without_bill(body: PurchaseNoteWithoutBillIn, uow: BusinessUoW, request: Request,
                                   clock: Annotated[Clock, Depends(get_clock)],
                                   idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """Records a supplier's note whose bill is not in Kartaa (#890). It changes no stock."""
    fields = _note_fields(body, clock.today())
    return _once(uow, request, idempotency_key, body.model_dump(mode="json"),
                 lambda: _note_out(purchase_notes.add_without_bill(uow, **fields)))


@router.post("/b/{business_id}/purchase-drafts/{draft_id}/note", status_code=http.HTTP_201_CREATED,
             response_model=PurchaseNoteOut, dependencies=CREATE)
def record_draft_as_note(draft_id: str, body: PurchaseNoteWithoutBillIn, uow: BusinessUoW, request: Request,
                         clock: Annotated[Clock, Depends(get_clock)],
                         idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """Records an uploaded credit- or debit-note file as a supplier note (#890), instead of confirming it as a bill."""
    fields = _note_fields(body, clock.today())
    return _once(uow, request, idempotency_key, {"draft": draft_id, **body.model_dump(mode="json")},
                 lambda: _note_out(purchase_notes.from_draft(uow, parse_id(draft_id), **fields)))


@router.get("/b/{business_id}/purchase-invoices/{review_id}/notes", response_model=PurchaseNotesOut, dependencies=VIEW)
def list_purchase_notes(review_id: str, uow: BusinessUoW):
    return PurchaseNotesOut(notes=[_note_out(n) for n in purchase_notes.list_for(uow, parse_id(review_id))])


@router.post("/b/{business_id}/purchase-invoices/{review_id}/notes", status_code=http.HTTP_201_CREATED,
             response_model=PurchaseNoteOut, dependencies=CREATE)
def add_purchase_note(review_id: str, body: PurchaseNoteIn, uow: BusinessUoW, request: Request,
                      clock: Annotated[Clock, Depends(get_clock)],
                      idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """Records a supplier's credit or debit note. It changes no stock; the GSTR-3B purchase-bills tab nets it."""
    amounts = {name: to_decimal(getattr(body, name), name) for name in purchase_notes.AMOUNTS}

    def make():
        return _note_out(purchase_notes.add(uow, parse_id(review_id), kind=body.kind, note_number=body.note_number,
                                            note_date=body.note_date, amounts=amounts, today=clock.today()))
    if idempotency_key is None:
        return make()
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"review": review_id, **body.model_dump(mode="json")},
                    operation=lambda: make().model_dump(mode="json"))


class PurchaseCodeCheckOut(BaseModel):
    code: str
    available: bool


@router.get("/b/{business_id}/purchase-code-check", response_model=PurchaseCodeCheckOut, dependencies=VIEW)
def check_item_code(code: Annotated[str, Query(max_length=40)], uow: BusinessUoW):
    """For the review screen: is this product code free? The confirm still refuses a taken code."""
    return PurchaseCodeCheckOut(code=code.strip(), available=not code_in_use(uow.tx, code))


class PurchaseDuplicateCheckOut(BaseModel):
    duplicate: bool


@router.get("/b/{business_id}/purchase-duplicate-check", response_model=PurchaseDuplicateCheckOut, dependencies=VIEW)
def check_duplicate(supplier_gstin: Annotated[str, Query(max_length=40)], doc_number: Annotated[str, Query(max_length=40)],
                    doc_date: date, uow: BusinessUoW):
    """For the review screen (#645): is this supplier invoice already confirmed here? Asked once the GSTIN, number and
    date are typed, so nobody types every line of a bill the confirm would refuse. The confirm still refuses."""
    return PurchaseDuplicateCheckOut(duplicate=purchases.already_confirmed(uow, supplier_gstin=supplier_gstin,
                                                                           doc_number=doc_number, doc_date=doc_date))
