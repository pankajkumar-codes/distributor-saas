"""GSTR-2B matching routes (#597, D-136) under /api/v1/b/{business_id}/gstr2b.

Off until refdata `purchases.gstr2b.enabled` is true: while it is off every route here is a 404, checked before
anything else. Same permissions as purchase bills: owner and admin upload (`uploads.create`), the CA also reads
(`uploads.view`). Refusals are 404 (LLD-0). A file goes to the object store on a presigned POST; `complete` queues the
read; the client polls the job, then asks for the period's matching, which is computed on every read.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request
from fastapi import status as http
from pydantic import BaseModel, ConfigDict, Field, StrictInt

from platform_common import jobs, storage
from platform_common.clock import Clock, get_clock
from platform_common.errors import Conflict
from platform_common.idempotency import run_once
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, parse_id

from . import gstr2b
from . import jobs as import_jobs

router = APIRouter(tags=["gstr2b"])
CREATE = [Depends(require(Permission.UPLOADS_CREATE))]
VIEW = [Depends(require(Permission.UPLOADS_VIEW))]
RECENT_FILES = 20  # uploads listed under the upload box, newest first


class Gstr2bFileStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: Annotated[str, Field(max_length=gstr2b.MAX_FILE_NAME)]
    size_bytes: StrictInt


class Gstr2bPresignedPostOut(BaseModel):
    url: str
    fields: dict[str, str]
    expires_at: datetime


class Gstr2bFileStartOut(BaseModel):
    file_id: str
    upload: Gstr2bPresignedPostOut


class Gstr2bJobRef(BaseModel):
    job_id: str


class Gstr2bFileOut(BaseModel):
    id: str
    file_name: str
    status: Literal["pending", "received", "read", "rejected"]
    reject_reason: str | None
    reject_message: str | None
    period: str | None  # YYYY-MM, once read
    generated_on: date | None  # the date the portal made this GSTR-2B, when the file says
    record_count: int | None
    other_counts: dict[str, int]  # sections not matched yet (ISD, imports and so on): documents per section
    created_at: datetime


class Gstr2bPeriodOut(BaseModel):
    period: str
    file: Gstr2bFileOut  # the latest read file for the period: the one matched
    replaced: int  # earlier files for the same period, kept but no longer matched


class Gstr2bOverviewOut(BaseModel):
    periods: list[Gstr2bPeriodOut]
    files: list[Gstr2bFileOut]


class Gstr2bAmountsOut(BaseModel):
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal
    tax: Decimal


class Gstr2bBillOut(BaseModel):
    kind: Literal["bill", "credit", "debit"]
    review_id: str | None  # the confirmed bill (for a note, the bill it is recorded on; None if it has none, #890)
    supplier_gstin: str
    supplier_name: str | None
    number: str
    doc_date: date
    reverse_charge: bool
    amounts: Gstr2bAmountsOut


class Gstr2bRecordOut(BaseModel):
    position: int
    section: Literal["b2b", "b2ba", "cdnr", "cdnra"]
    doc_type: Literal["invoice", "credit", "debit"]
    supplier_gstin: str
    supplier_name: str | None
    doc_number: str
    original_number: str | None  # an amendment's original number
    doc_date: date
    reverse_charge: bool
    itc_available: bool
    itc_reason: str | None  # the portal's own reason code, shown as given
    supplier_period: str | None
    supplier_filed_on: date | None
    amounts: Gstr2bAmountsOut


Status = Literal["matched", "date_differs", "amounts_differ", "possible", "only_in_2b", "itc_not_available"]
Ims = Literal["accept", "accept_if_same", "accept_lower", "pending_higher", "pending_tax_type", "pending_find_bill",
              "check_number", "accept_credit", "ask_supplier_credit", "no_ims_rcm", "no_ims_itc"]


class Gstr2bResultOut(BaseModel):
    record: Gstr2bRecordOut
    status: Status
    ims: Ims
    bill: Gstr2bBillOut | None
    differs: list[str]
    at_risk: Decimal


class Gstr2bCountsOut(BaseModel):
    matched: int
    need_a_look: int
    only_in_2b: int
    missing: int


class Gstr2bReportOut(BaseModel):
    period: str
    file: Gstr2bFileOut
    replaced: list[Gstr2bFileOut]
    counts: Gstr2bCountsOut
    at_risk: Decimal
    results: list[Gstr2bResultOut]
    missing: list[Gstr2bBillOut]  # confirmed bills and supplier notes in no current GSTR-2B


def _file_out(f: gstr2b.G2bFile) -> Gstr2bFileOut:
    return Gstr2bFileOut(id=str(f.id), file_name=f.file_name, status=f.status, reject_reason=f.reject_reason,
                         reject_message=f.reject_message, period=f.period, generated_on=f.generated_on,
                         record_count=f.record_count, other_counts=dict(f.other_counts or {}), created_at=f.created_at)


def _amounts(x) -> Gstr2bAmountsOut:
    return Gstr2bAmountsOut(taxable_value=x.taxable_value, igst=x.igst, cgst=x.cgst, sgst=x.sgst, cess=x.cess, tax=x.tax)


def _bill_out(b: gstr2b.Bill) -> Gstr2bBillOut:
    return Gstr2bBillOut(kind=b.kind, review_id=None if b.review_id is None else str(b.review_id), supplier_gstin=b.supplier_gstin,
                         supplier_name=b.supplier_name, number=b.number, doc_date=b.doc_date,
                         reverse_charge=b.reverse_charge, amounts=_amounts(b))


def _record_out(r: gstr2b.Record) -> Gstr2bRecordOut:
    return Gstr2bRecordOut(position=r.position, section=r.section, doc_type=r.doc_type, supplier_gstin=r.supplier_gstin,
                           supplier_name=r.supplier_name, doc_number=r.doc_number, original_number=r.original_number,
                           doc_date=r.doc_date, reverse_charge=r.reverse_charge, itc_available=r.itc_available,
                           itc_reason=r.itc_reason, supplier_period=r.supplier_period,
                           supplier_filed_on=r.supplier_filed_on, amounts=_amounts(r))


@router.get("/b/{business_id}/gstr2b", response_model=Gstr2bOverviewOut, dependencies=VIEW)
def overview(uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """The periods uploaded (each with the file that is matched) and the latest uploads, rejected ones included.
    A 404 while the switch is off, which is how the screens know to hide."""
    gstr2b.require_enabled(uow, clock.today())
    return Gstr2bOverviewOut(
        periods=[Gstr2bPeriodOut(period=f.period, file=_file_out(f), replaced=n) for f, n in gstr2b.periods(uow)],
        files=[_file_out(f) for f in gstr2b.list_files(uow, RECENT_FILES)])


@router.post("/b/{business_id}/gstr2b/files", status_code=http.HTTP_201_CREATED, response_model=Gstr2bFileStartOut,
             dependencies=CREATE)
def start_file(body: Gstr2bFileStartIn, request: Request, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)],
               idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """A GSTR-2B file and a presigned POST for exactly its key, type and declared size."""
    today = clock.today()
    gstr2b.require_enabled(uow, today)

    def start():
        return {"file_id": str(gstr2b.start(uow, body.file_name, body.size_bytes, today).id)}

    done = run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload=body.model_dump(mode="json"), operation=start)
    f = gstr2b.get_file(uow, parse_id(done["file_id"]))
    if f.status != "pending":
        raise Conflict("upload_already_started", "This upload has already moved on. Start a new one")
    post = storage.get_store().presign_post(uow.principal.business_id, f.s3_key, max_bytes=f.size_bytes,
                                           content_type="application/json")
    return Gstr2bFileStartOut(file_id=str(f.id), upload=Gstr2bPresignedPostOut(url=post.url, fields=post.fields,
                                                                              expires_at=post.expires_at))


@router.post("/b/{business_id}/gstr2b/files/{file_id}/complete", status_code=http.HTTP_202_ACCEPTED,
             response_model=Gstr2bJobRef, dependencies=CREATE)
def complete_file(file_id: str, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """The upload finished: check it is there, then queue the read. Calling it again returns the same job."""
    today = clock.today()
    gstr2b.require_enabled(uow, today)
    f = gstr2b.received(uow, parse_id(file_id), today)
    return Gstr2bJobRef(job_id=str(jobs.create(uow, import_jobs.GSTR2B_PARSE, natural_key=str(f.id))))


@router.get("/b/{business_id}/gstr2b/files/{file_id}", response_model=Gstr2bFileOut, dependencies=VIEW)
def get_file(file_id: str, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    gstr2b.require_enabled(uow, clock.today())
    return _file_out(gstr2b.get_file(uow, parse_id(file_id)))


@router.get("/b/{business_id}/gstr2b/periods/{period}", response_model=Gstr2bReportOut, dependencies=VIEW)
def period_report(period: str, uow: BusinessUoW, clock: Annotated[Clock, Depends(get_clock)]):
    """The period's matching, from its latest read file and the bills confirmed now. `period` is YYYY-MM."""
    today = clock.today()
    gstr2b.require_enabled(uow, today)
    rep = gstr2b.report(uow, period, today)
    results = rep.match.results
    matched = sum(1 for r in results if r.status == "matched")
    return Gstr2bReportOut(
        period=period, file=_file_out(rep.file), replaced=[_file_out(f) for f in rep.replaced],
        counts=Gstr2bCountsOut(matched=matched, need_a_look=len(results) - matched,
                               only_in_2b=sum(1 for r in results if r.status == "only_in_2b"),
                               missing=len(rep.match.missing)),
        at_risk=rep.match.at_risk,
        results=[Gstr2bResultOut(record=_record_out(r.record), status=r.status, ims=r.ims,
                                 bill=None if r.bill is None else _bill_out(r.bill), differs=list(r.differs),
                                 at_risk=r.at_risk) for r in results],
        missing=[_bill_out(b) for b in rep.match.missing])
