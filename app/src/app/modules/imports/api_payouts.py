"""Marketplace payout routes (#647, docs/PAYOUTS.md) under /api/v1/b/{business_id}/payouts.

Off until refdata `payouts.enabled` is true: while it is off every route here is a 404, checked before anything else.
Same permissions as other uploads: owner and admin upload (`uploads.create`), the CA also reads (`uploads.view`).
Refusals are 404 (LLD-0). A file goes to the object store on a presigned POST; `complete` queues the read; the client
polls the job, then asks for a month. Money goes out as 2-place decimal strings.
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

from . import jobs as import_jobs
from . import payouts

router = APIRouter(tags=["payouts"])
CREATE = [Depends(require(Permission.UPLOADS_CREATE))]
VIEW = [Depends(require(Permission.UPLOADS_VIEW))]
RECENT_FILES = 20  # uploads listed under the upload box, newest first
Today = Annotated[Clock, Depends(get_clock)]
Marketplace = Literal["meesho", "flipkart", "amazon"]


def _m(x: Decimal | None) -> str | None:
    return None if x is None else str(Decimal(x).quantize(payouts.payouts_meesho.CENT))


class PayoutFileStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    marketplace: Marketplace
    file_name: Annotated[str, Field(max_length=payouts.MAX_FILE_NAME)]
    size_bytes: StrictInt


class PayoutPresignedPostOut(BaseModel):
    url: str
    fields: dict[str, str]
    expires_at: datetime


class PayoutFileStartOut(BaseModel):
    file_id: str
    upload: PayoutPresignedPostOut


class PayoutJobRef(BaseModel):
    job_id: str


class PayoutFileOut(BaseModel):
    id: str
    file_name: str
    marketplace: Marketplace
    report: Literal["payments_to_date", "settled_transactions", "transactions"]
    status: Literal["pending", "received", "read", "rejected"]
    reject_reason: str | None
    reject_message: str | None
    period_from: date | None  # first and last payment date in the file, once read
    period_to: date | None
    line_count: int | None
    held_count: int | None  # lines kept but in no total
    other_counts: dict[str, int]  # data rows on sheets not read yet (Ads Cost and the like), per sheet
    created_at: datetime


class PayoutMonthRefOut(BaseModel):
    month: str
    marketplace: Marketplace
    lines: int


class PayoutOverviewOut(BaseModel):
    months: list[PayoutMonthRefOut]
    files: list[PayoutFileOut]


class PayoutTotalsOut(BaseModel):
    final_settlement: str  # what Meesho says it paid for these lines
    sale_amount: str
    return_amount: str
    fees: str  # fees, charges and their adjustments, as Meesho signs them
    tcs: str
    tds: str
    compensation: str
    claims: str
    recovery: str


class PayoutLineOut(BaseModel):
    id: str
    file_id: str
    row_number: int
    sub_order: str | None
    transaction_id: str | None
    payment_date: date | None
    order_date: date | None
    dispatch_date: date | None
    status: str | None
    price_type: str | None
    order_source: str | None
    sku: str | None
    catalog_id: str | None
    gst_percent: str | None
    quantity: str | None
    final_settlement: str | None
    sale_amount: str | None
    return_amount: str | None
    fees: str | None
    tcs: str | None
    tds: str | None
    compensation: str | None
    claims: str | None
    recovery: str | None
    parts: dict[str, str]  # each part of the settlement amount by the marketplace's column letter
    reasons: dict[str, str]
    hold: str | None
    hold_message: str | None
    order_id: str | None  # Flipkart's Order ID; None for Meesho


class PayoutMonthOut(BaseModel):
    month: str
    marketplace: Marketplace
    estimate_note: str  # what the marketplace says about these amounts, and that payouts are not sales
    totals: PayoutTotalsOut
    transactions: int
    replaced: int
    lines: list[PayoutLineOut]
    held: list[PayoutLineOut]


CONTENT_TYPES = {"zip": "application/zip", "csv": "text/csv",
                 "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
NOT_SALES = "Payouts are not sales: nothing here changes your GST returns."
ESTIMATE_NOTES = {
    "meesho": f"Meesho says these amounts are estimates that can change once logistics costs are set. {NOT_SALES}",
    "flipkart": f"These are payments Flipkart has settled, as its report shows them. {NOT_SALES}",
    "amazon": f"These are amounts Amazon posted to your account; transfers to your bank are shown but not counted as"
              f" earnings. {NOT_SALES}",
}


def _file_out(f: payouts.PayoutFile) -> PayoutFileOut:
    return PayoutFileOut(id=str(f.id), file_name=f.file_name, marketplace=f.marketplace, report=f.report,
                         status=f.status, reject_reason=f.reject_reason, reject_message=f.reject_message,
                         period_from=f.period_from, period_to=f.period_to, line_count=f.line_count,
                         held_count=f.held_count, other_counts=dict(f.other_counts or {}), created_at=f.created_at)


def _line_out(ln: payouts.PayoutLine) -> PayoutLineOut:
    return PayoutLineOut(
        id=str(ln.id), file_id=str(ln.file_id), row_number=ln.row_number, sub_order=ln.sub_order,
        transaction_id=ln.transaction_id, payment_date=ln.payment_date, order_date=ln.order_date,
        dispatch_date=ln.dispatch_date, status=ln.status, price_type=ln.price_type, order_source=ln.order_source,
        sku=ln.sku, catalog_id=ln.catalog_id,
        gst_percent=None if ln.gst_percent is None else format(ln.gst_percent.normalize(), "f"),
        quantity=None if ln.quantity is None else format(ln.quantity.normalize(), "f"),
        **{h: _m(getattr(ln, h)) for h in payouts.HEADS}, parts=dict(ln.parts or {}), reasons=dict(ln.reasons or {}),
        hold=ln.hold, hold_message=ln.hold_message, order_id=ln.order_id)


@router.get("/b/{business_id}/payouts", response_model=PayoutOverviewOut, dependencies=VIEW)
def overview(uow: BusinessUoW, clock: Today):
    """The months with payout lines, and the latest uploads, rejected ones included. A 404 while the switch is off,
    which is how the screens know to hide."""
    payouts.require_enabled(uow, clock.today())
    uow.become_read_only()
    return PayoutOverviewOut(
        months=[PayoutMonthRefOut(month=m, marketplace=mk, lines=n) for m, mk, n in payouts.months(uow)],
        files=[_file_out(f) for f in payouts.list_files(uow, RECENT_FILES)])


@router.post("/b/{business_id}/payouts/files", status_code=http.HTTP_201_CREATED, response_model=PayoutFileStartOut,
             dependencies=CREATE)
def start_file(body: PayoutFileStartIn, request: Request, uow: BusinessUoW, clock: Today,
               idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
    """A payout file and a presigned POST for exactly its key and declared size."""
    today = clock.today()
    payouts.require_enabled(uow, today)

    def start():
        return {"file_id": str(payouts.start(uow, body.marketplace, body.file_name, body.size_bytes, today).id)}

    done = run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload=body.model_dump(mode="json"), operation=start)
    f = payouts.get_file(uow, parse_id(done["file_id"]))
    if f.status != "pending":
        raise Conflict("upload_already_started", "This upload has already moved on. Start a new one")
    kind = CONTENT_TYPES[f.file_name.lower().rsplit(".", 1)[-1]]
    post = storage.get_store().presign_post(uow.principal.business_id, f.s3_key, max_bytes=f.size_bytes,
                                           content_type=kind)
    return PayoutFileStartOut(file_id=str(f.id), upload=PayoutPresignedPostOut(url=post.url, fields=post.fields,
                                                                              expires_at=post.expires_at))


@router.post("/b/{business_id}/payouts/files/{file_id}/complete", status_code=http.HTTP_202_ACCEPTED,
             response_model=PayoutJobRef, dependencies=CREATE)
def complete_file(file_id: str, uow: BusinessUoW, clock: Today):
    """The upload finished: check it is there, then queue the read. Calling it again returns the same job."""
    today = clock.today()
    payouts.require_enabled(uow, today)
    f = payouts.received(uow, parse_id(file_id), today)
    return PayoutJobRef(job_id=str(jobs.create(uow, import_jobs.PAYOUT_PARSE, natural_key=str(f.id))))


@router.get("/b/{business_id}/payouts/files/{file_id}", response_model=PayoutFileOut, dependencies=VIEW)
def get_file(file_id: str, uow: BusinessUoW, clock: Today):
    payouts.require_enabled(uow, clock.today())
    uow.become_read_only()
    return _file_out(payouts.get_file(uow, parse_id(file_id)))


@router.get("/b/{business_id}/payouts/{marketplace}/months/{month}", response_model=PayoutMonthOut,
            dependencies=VIEW)
def month_summary(marketplace: str, month: str, uow: BusinessUoW, clock: Today):
    """One marketplace's payouts for a month (YYYY-MM, by payment date): totals, every line counted, and the lines
    held out of the totals with the reason. Each sub-order and transaction counts once, from the latest file."""
    payouts.require_enabled(uow, clock.today())
    uow.become_read_only()
    m = payouts.month(uow, marketplace, month)
    return PayoutMonthOut(month=m.month, marketplace=m.marketplace, estimate_note=ESTIMATE_NOTES[m.marketplace],
                          totals=PayoutTotalsOut(**{h: _m(v) for h, v in m.totals.items()}),
                          transactions=m.transactions, replaced=m.replaced, lines=[_line_out(x) for x in m.lines],
                          held=[_line_out(x) for x in m.held])
