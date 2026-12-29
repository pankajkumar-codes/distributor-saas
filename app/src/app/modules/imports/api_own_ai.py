"""Own sales invoices made outside Kartaa, read by AI (#732), under /api/v1/b/{business_id}.

A file goes to the object store on a presigned POST, `complete` queues the read, the client polls the job and then
lists the file's drafts. The seller checks a draft (`check`, read-only), then confirms it with the values they checked,
or sets it aside. A confirmed invoice is in the return the same moment, through the existing upload confirm. Same
permissions as the other uploads: owner and admin upload and confirm (`uploads.create`), the CA also reads
(`uploads.view`). Another business's file or draft is a 404 (LLD-0).
"""

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi import status as http
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt

from platform_common import jobs, storage
from platform_common.clock import Clock, get_clock
from platform_common.errors import Conflict
from platform_common.idempotency import run_once
from platform_common.paging import PageParams, page_params
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, parse_id

from . import jobs as import_jobs
from . import own_ai

router = APIRouter(tags=["own-ai-invoices"])
CREATE = [Depends(require(Permission.UPLOADS_CREATE))]
VIEW = [Depends(require(Permission.UPLOADS_VIEW))]
Amount = Annotated[str, Field(max_length=24)]  # decimal text, parsed in own_ai.check, never a float
DocType = Literal["Invoice", "Credit note", "Debit note"]


class OwnAiStatusOut(BaseModel):
    enabled: bool  # the switch is on (or the local demo's practice reader is registered)
    reads_left: int  # #957: how many more files the business may have read this month


@router.get("/b/{business_id}/own-ai-status", response_model=OwnAiStatusOut, dependencies=VIEW)
def status(uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    return OwnAiStatusOut(enabled=own_ai.enabled(uow, clock.today()), reads_left=own_ai.reads_left(uow, clock.today()))


class OwnAiFileStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: Annotated[str, Field(max_length=own_ai.MAX_FILE_NAME)]
    size_bytes: StrictInt


class OwnAiPresignedPostOut(BaseModel):
    url: str
    fields: dict[str, str]
    expires_at: datetime


class OwnAiFileStartOut(BaseModel):
    file_id: str
    upload: OwnAiPresignedPostOut


class OwnAiJobRef(BaseModel):
    job_id: str


class OwnAiFileOut(BaseModel):
    id: str
    file_name: str
    size_bytes: int
    kind: Literal["pdf", "image"]
    status: Literal["pending", "received", "read", "rejected"]
    reject_reason: str | None
    reject_message: str | None
    created_at: datetime


class OwnAiFilesOut(BaseModel):
    files: list[OwnAiFileOut]
    has_more: bool


def _file_out(f: own_ai.AiFile) -> OwnAiFileOut:
    return OwnAiFileOut(id=str(f.id), file_name=f.file_name, size_bytes=f.size_bytes, kind=f.kind, status=f.status,
                        reject_reason=f.reject_reason, reject_message=f.reject_message, created_at=f.created_at)


@router.post("/b/{business_id}/own-ai-files", status_code=http.HTTP_201_CREATED, response_model=OwnAiFileStartOut,
             dependencies=CREATE)
def start_file(body: OwnAiFileStartIn, request: Request, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)],
               idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """A file and a presigned POST for exactly its key, type and declared size. Refused while AI reading is off."""
    today = clock.today()

    def start():
        return {"file_id": str(own_ai.start(uow, body.file_name, body.size_bytes, today).id)}

    done = run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload=body.model_dump(mode="json"), operation=start)
    f = own_ai.get_file(uow, parse_id(done["file_id"]))
    if f.status != "pending":
        raise Conflict("upload_already_started", "This upload has already moved on. Start a new one")
    post = storage.get_store().presign_post(uow.principal.business_id, f.s3_key, max_bytes=f.size_bytes,
                                           content_type=own_ai.content_type_for(f.file_name))
    return OwnAiFileStartOut(file_id=str(f.id), upload=OwnAiPresignedPostOut(url=post.url, fields=post.fields,
                                                                            expires_at=post.expires_at))


@router.post("/b/{business_id}/own-ai-files/{file_id}/complete", status_code=http.HTTP_202_ACCEPTED,
             response_model=OwnAiJobRef, dependencies=CREATE)
def complete_file(file_id: str, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """The upload finished: check it is there, then queue the read. Calling it again returns the same job."""
    f = own_ai.received(uow, parse_id(file_id), clock.today())
    return OwnAiJobRef(job_id=str(jobs.create(uow, import_jobs.OWN_AI_PARSE, natural_key=str(f.id))))


@router.get("/b/{business_id}/own-ai-files", response_model=OwnAiFilesOut, dependencies=VIEW)
def list_files(uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)]):
    found, more = own_ai.list_files(uow, page.limit, page.offset)
    return OwnAiFilesOut(files=[_file_out(f) for f in found], has_more=more)


@router.get("/b/{business_id}/own-ai-files/{file_id}", response_model=OwnAiFileOut, dependencies=VIEW)
def get_file(file_id: str, uow: BusinessUoW):
    return _file_out(own_ai.get_file(uow, parse_id(file_id)))


class OwnAiDraftLineOut(BaseModel):
    page: int
    description: str | None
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


class OwnAiDraftOut(BaseModel):
    id: str
    file_id: str
    file_name: str
    ordinal: int
    # "ai_bedrock_v1" (read by AI), "ai_practice_v1" (the local demo's practice reading), or "none" (not read: see
    # skip_message, and type it in)
    reader: str
    practice: bool
    skip_reason: str | None
    skip_message: str | None
    pages: list[int]
    doc_type: str | None
    seller_gstin: str | None  # as read; the screen shows the business's own and flags a different one
    doc_number: str | None
    doc_date: str | None  # as read, DD-MM-YYYY
    original_number: str | None
    buyer_gstin: str | None
    place_of_supply: str | None
    invoice_total: str | None
    unclear: list[str]
    lines: list[OwnAiDraftLineOut]
    decision: Literal["confirmed", "set_aside"] | None
    created_at: datetime


class OwnAiDraftsOut(BaseModel):
    drafts: list[OwnAiDraftOut]
    has_more: bool


def _draft_out(d: own_ai.Draft) -> OwnAiDraftOut:
    return OwnAiDraftOut(
        id=str(d.id), file_id=str(d.file_id), file_name=d.file_name, ordinal=d.ordinal, reader=d.reader_id,
        practice=d.practice, skip_reason=d.skip_reason, skip_message=d.skip_message, pages=d.pages,
        doc_type=d.doc_type, seller_gstin=d.seller_gstin, doc_number=d.doc_number, doc_date=d.doc_date,
        original_number=d.original_number, buyer_gstin=d.buyer_gstin, place_of_supply=d.place_of_supply,
        invoice_total=d.invoice_total, unclear=d.unclear, decision=d.decision, created_at=d.created_at,
        lines=[OwnAiDraftLineOut(**{k: ln.get(k) for k in OwnAiDraftLineOut.model_fields if k != "unclear"},
                                 unclear=list(ln.get("unclear") or [])) for ln in d.lines])


@router.get("/b/{business_id}/own-ai-drafts", response_model=OwnAiDraftsOut, dependencies=VIEW)
def list_drafts(uow: BusinessUoW, page: Annotated[PageParams, Depends(page_params)], file_id: Annotated[str | None, Query(max_length=64)] = None,
                open_only: bool = False):
    found, more = own_ai.list_drafts(uow, page.limit, page.offset, None if file_id is None else parse_id(file_id),
                                     open_only)
    return OwnAiDraftsOut(drafts=[_draft_out(d) for d in found], has_more=more)


@router.get("/b/{business_id}/own-ai-drafts/{draft_id}", response_model=OwnAiDraftOut, dependencies=VIEW)
def get_draft(draft_id: str, uow: BusinessUoW):
    return _draft_out(own_ai.get_draft(uow, parse_id(draft_id)))


class OwnAiLineIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hsn: Annotated[str, Field(max_length=8)]
    quantity: Amount
    unit: Annotated[str, Field(max_length=40)]
    taxable_value: Amount
    gst_rate: Amount
    igst: Amount = "0"
    cgst: Amount = "0"
    sgst: Amount = "0"
    cess: Amount = "0"


class OwnAiInvoiceIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    doc_type: DocType
    doc_number: Annotated[str, Field(max_length=40)]
    doc_date: date
    original_number: Annotated[str | None, Field(max_length=40)] = None
    original_date: date | None = None
    buyer_gstin: Annotated[str | None, Field(max_length=15)] = None
    place_of_supply: Annotated[str, Field(max_length=60)]
    invoice_total: Amount | None = None
    lines: Annotated[list[OwnAiLineIn], Field(max_length=own_ai.MAX_LINES)]


class OwnAiConfirmIn(OwnAiInvoiceIn):
    amounts_as_printed: StrictBool = False  # the seller's tick: the invoice really shows the amounts that differ


class OwnAiFindingOut(BaseModel):
    code: str
    level: Literal["block", "difference", "info"]
    message: str
    line_no: int | None
    field: str | None


class OwnAiCheckOut(BaseModel):
    findings: list[OwnAiFindingOut]
    blocked: bool
    differences: bool
    return_month: str | None  # "YYYY-MM": the month whose GSTR-1 the invoice goes into


def _invoice(body: OwnAiInvoiceIn) -> own_ai.InvoiceIn:
    return own_ai.InvoiceIn(
        doc_type=body.doc_type, doc_number=body.doc_number, doc_date=body.doc_date,
        place_of_supply=body.place_of_supply, buyer_gstin=body.buyer_gstin, original_number=body.original_number,
        original_date=body.original_date, invoice_total=body.invoice_total,
        lines=[own_ai.LineIn(**ln.model_dump()) for ln in body.lines])


@router.post("/b/{business_id}/own-ai-drafts/{draft_id}/check", response_model=OwnAiCheckOut, dependencies=CREATE)
def check_draft(draft_id: str, body: OwnAiInvoiceIn, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """Read-only: what confirming these values would find. The screen calls it as the seller edits."""
    res = own_ai.check(uow, own_ai.get_draft(uow, parse_id(draft_id)), _invoice(body), clock.today())
    return OwnAiCheckOut(findings=[OwnAiFindingOut(**f.__dict__) for f in res.findings], blocked=res.blocked,
                         differences=res.differences, return_month=res.return_month)


class OwnAiConfirmedOut(BaseModel):
    review_id: str
    draft_id: str
    run_id: str
    documents: int
    lines: int
    return_month: str


@router.post("/b/{business_id}/own-ai-drafts/{draft_id}/confirm", status_code=http.HTTP_201_CREATED,
             response_model=OwnAiConfirmedOut, dependencies=CREATE)
def confirm_draft(draft_id: str, body: OwnAiConfirmIn, uow: BusinessUoW, request: Request,
                  clock: Annotated[Clock, Depends(get_clock)],
                  idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """The seller confirms the invoice with the values they checked. Once; a second call is a conflict, not a second
    invoice. With an Idempotency-Key, a retry of the same request returns the first answer."""

    def run():
        done = own_ai.confirm(uow, parse_id(draft_id), _invoice(body), body.amounts_as_printed, clock)
        return OwnAiConfirmedOut(review_id=str(done.review_id), draft_id=str(done.draft_id), run_id=str(done.run_id),
                                 documents=done.documents, lines=done.lines, return_month=done.return_month)

    if idempotency_key is None:
        return run()
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"draft": draft_id, **body.model_dump(mode="json")},
                    operation=lambda: run().model_dump(mode="json"))


@router.post("/b/{business_id}/own-ai-drafts/{draft_id}/set-aside", response_model=OwnAiDraftOut, dependencies=CREATE)
def set_aside_draft(draft_id: str, uow: BusinessUoW, request: Request,
                    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    if idempotency_key is None:
        return _draft_out(own_ai.set_aside(uow, parse_id(draft_id)))
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"draft": draft_id},
                    operation=lambda: _draft_out(own_ai.set_aside(uow, parse_id(draft_id))).model_dump(mode="json"))
