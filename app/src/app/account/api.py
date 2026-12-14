"""Download all your data (issue #699, docs/ACCOUNT_CLOSURE.md).

    POST /b/{b}/data-exports          -> 202 {job_id}           (owner; Idempotency-Key)
    GET  /b/{b}/data-exports/latest   -> the latest export's status, or none
    GET  /b/{b}/data-exports/{job_id} -> preparing | ready (60-second link) | expired | failed

Every route is a 404 while refdata `account.data_export.enabled` is off, and needs `business.export` (owner only).
"""

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel

from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny
from platform_common.idempotency import run_once
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, UnitOfWork, parse_id

from . import export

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
