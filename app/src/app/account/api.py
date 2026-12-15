"""Download all your data (issue #699, docs/ACCOUNT_CLOSURE.md).

    POST /b/{b}/data-exports          -> 202 {job_id}           (owner; Idempotency-Key)
    GET  /b/{b}/data-exports/latest   -> the latest export's status, or none
    GET  /b/{b}/data-exports/{job_id} -> preparing | ready (60-second link) | expired | failed

Every route is a 404 while refdata `account.data_export.enabled` is off, and needs `business.export` (owner only).
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from pydantic import BaseModel, Field

from platform_common.auth import current_caller
from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny
from platform_common.idempotency import run_once
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, UnitOfWork, parse_id

from . import closure, export

router = APIRouter(tags=["account"])


class DataExportRef(BaseModel):
    job_id: str


class DataExportOut(BaseModel):
    status: Literal["none", "preparing", "ready", "expired", "failed"]
    job_id: str | None = None
    requested_at: datetime | None = None
    finished_at: datetime | None = None
    expires_at: datetime | None = None  # when the ZIP is deleted; export again after that
    size_bytes: int | None = None
    pdfs_waiting: int | None = None  # documents whose PDF was still being made; export again to include them
    url: str | None = None  # when ready: a link good for 60 seconds
    error_code: str | None = None  # when failed: not_allowed, not_enabled, ...


def _on(uow: UnitOfWork, clock: Clock) -> None:
    if not export.enabled(uow.tx, clock.today()):
        raise Deny("not_found")


@router.post(
    "/b/{business_id}/data-exports",
    status_code=202,
    response_model=DataExportRef,
    dependencies=[Depends(require(Permission.BUSINESS_EXPORT))],
)
def start_data_export(
    uow: BusinessUoW,
    request: Request,
    idempotency_key: str | None = Header(None),
    clock: Clock = Depends(get_clock),
):
    """Starts a ZIP of everything the business holds, or returns the one still being made. Logged as
    `business.data_export`; poll GET .../data-exports/{job_id}."""
    _on(uow, clock)
    return run_once(
        uow.tx,
        uow.principal.business_id,
        idempotency_key,
        method="POST",
        route=request.scope["route"].path,
        payload={},
        operation=lambda: {"job_id": str(export.start(uow))},
    )


@router.get(
    "/b/{business_id}/data-exports/latest",
    response_model=DataExportOut,
    dependencies=[Depends(require(Permission.BUSINESS_EXPORT))],
)
def latest_data_export(uow: BusinessUoW, clock: Clock = Depends(get_clock)):
    _on(uow, clock)
    return export.status(uow)


@router.get(
    "/b/{business_id}/data-exports/{job_id}",
    response_model=DataExportOut,
    dependencies=[Depends(require(Permission.BUSINESS_EXPORT))],
)
def data_export(job_id: str, uow: BusinessUoW, clock: Clock = Depends(get_clock)):
    _on(uow, clock)
    return export.status(uow, parse_id(job_id))


# --- Closing a business (issue #699 part 2, D-157) -------------------------------------------------------------------
#
#     GET    /b/{b}/closure        what the closing page shows
#     POST   /b/{b}/closure/offer  accept the free month and stay
#     POST   /b/{b}/closure        close: survey, typed name, recent download, recent sign-in (409 reauth_required)
#     DELETE /b/{b}/closure        undo while closing
#
# Owner only (business.close); every route is a 404 while account.closure.enabled (or the data export switch) is off.


class ReasonOut(BaseModel):
    code: str
    label: str


class ClosureOut(BaseModel):
    closing: bool
    requested_at: datetime | None = None
    erase_after: datetime | None = None  # when the data is erased unless the owner undoes the closing
    call_me: bool | None = None
    download_ready: bool  # a download finished recently enough to close
    offer_available: bool
    offer_months: int
    window_days: int
    reasons: list[ReasonOut]


class OfferOut(BaseModel):
    months: int


class CloseIn(BaseModel):
    reasons: list[Annotated[str, Field(max_length=60)]] = Field(min_length=1, max_length=10)  # codes from the exit survey
    comment: str | None = Field(default=None, max_length=2000)
    call_me: bool = False
    phone: str | None = Field(default=None, max_length=20, pattern=r"^\+?[0-9 ]{7,19}$")
    confirm_name: str = Field(max_length=300)
    offer_shown: bool = False  # the page showed the offer and the owner went on


class CloseOut(BaseModel):
    erase_after: datetime


@router.get(
    "/b/{business_id}/closure",
    response_model=ClosureOut,
    dependencies=[Depends(require(Permission.BUSINESS_CLOSE))],
)
def closure_state(uow: BusinessUoW, clock: Clock = Depends(get_clock)):
    closure.require_enabled(uow, clock.today())
    return closure.state(uow, clock.now(), clock.today())


@router.post(
    "/b/{business_id}/closure/offer",
    response_model=OfferOut,
    dependencies=[Depends(require(Permission.BUSINESS_CLOSE))],
)
def accept_offer(
    uow: BusinessUoW,
    request: Request,
    idempotency_key: str | None = Header(None),
    clock: Clock = Depends(get_clock),
):
    closure.require_enabled(uow, clock.today())
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method="POST",
                    route=request.scope["route"].path, payload={},
                    operation=lambda: closure.accept_offer(uow, clock.now(), clock.today()))


@router.post(
    "/b/{business_id}/closure",
    status_code=202,
    response_model=CloseOut,
    dependencies=[Depends(require(Permission.BUSINESS_CLOSE))],
)
def close_business(
    body: CloseIn,
    uow: BusinessUoW,
    request: Request,
    idempotency_key: str | None = Header(None),
    clock: Clock = Depends(get_clock),
):
    closure.require_enabled(uow, clock.today())
    caller = current_caller(request)
    return run_once(
        uow.tx, uow.principal.business_id, idempotency_key, method="POST", route=request.scope["route"].path,
        payload=body.model_dump(mode="json"),
        operation=lambda: jsonable(closure.start(
            uow, caller, clock.now(), clock.today(), reasons=body.reasons, comment=body.comment, call_me=body.call_me,
            phone=body.phone, confirm_name=body.confirm_name, offer_shown=body.offer_shown)),
    )


@router.delete(
    "/b/{business_id}/closure",
    status_code=204,
    dependencies=[Depends(require(Permission.BUSINESS_CLOSE))],
)
def undo_closing(uow: BusinessUoW, clock: Clock = Depends(get_clock)):
    closure.require_enabled(uow, clock.today())
    closure.undo(uow, clock.now())
    return Response(status_code=204)


def jsonable(out: dict) -> dict:
    return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in out.items()}
