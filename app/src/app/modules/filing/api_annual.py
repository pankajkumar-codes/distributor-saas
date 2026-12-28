"""Annual return (GSTR-9) routes (#706, docs/ANNUAL_RETURN.md) under /api/v1/b/{business_id}/annual-returns.

Off until refdata `filing.gstr9.enabled` is true: while it is off every route here is a 404, checked before anything
else. Reading needs `returns.prepare` (owner, admin, CA); recording an outcome needs `returns.lock`, the permission that
marks a monthly return filed; reopening needs `returns.unlock`. Another business's year, a year that is not listed, or a
business with no GSTIN is a 404. The figures are a check beside the portal's own, and the table mapping is provisional:
`mapping_status` says so on every worksheet.
"""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from app.modules.business.interface import get_profile
from app.modules.refdata import provenance_on
from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny
from platform_common.permissions import Permission, require
from platform_common.storage import get_store, key_for
from platform_common.uow import BusinessUoW

from .taxpayer import REGULAR
from . import annual, annual_excel, annual_files

router = APIRouter(prefix="/b/{business_id}/annual-returns", tags=["annual-return"])
PREPARE = [Depends(require(Permission.RETURNS_PREPARE)), REGULAR]  # #869: regular taxpayers only
LOCK = [Depends(require(Permission.RETURNS_LOCK))]
UNLOCK = [Depends(require(Permission.RETURNS_UNLOCK))]
Today = Annotated[Clock, Depends(get_clock)]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MonthStatus = Literal["filed", "not_filed", "not_in_kartaa", "upcoming"]


class AnnualOutcomeOut(BaseModel):
    kind: Literal["filed", "not_required"]
    filed_on: date | None  # filed only
    arn: str | None  # filed only
    recorded_at: datetime
    returns_not_counted: int  # the year's returns not marked filed in Kartaa when this was recorded


class AnnualYearOut(BaseModel):
    fy: str  # '2026-27'
    year_start: date
    year_end: date
    year_over: bool  # an outcome can be recorded only once the year is over
    due_date: date
    due_date_confirmed: bool  # false until the refdata row is expert- or CA-confirmed
    due_date_source_url: str | None
    returns_filed: int  # the year's GSTR-1 and GSTR-3B months marked filed in Kartaa, out of `returns_expected`
    returns_expected: int  # months that have started, twice (GSTR-1 and GSTR-3B)
    outcome: AnnualOutcomeOut | None


class AnnualYearsOut(BaseModel):
    gstin: str | None  # None: the business has no GSTIN, so there is nothing to list
    years: list[AnnualYearOut]  # newest first


class AnnualMonthOut(BaseModel):
    month: date  # its first day
    label: str  # 'Apr 2026'
    gstr1: MonthStatus
    gstr3b: MonthStatus
    iff_filed: bool  # a quarterly filer's month whose IFF was filed


class AnnualLineOut(BaseModel):
    code: str  # the GSTR-9 table: 4A, 4B, 4I, 4J, 6A, 7, 9
    label: str
    source: Literal["GSTR1", "GSTR3B"]
    returns: int  # how many filed returns gave a figure to this line
    taxable_value: Decimal | None  # None: the table has no taxable value column
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal


class AnnualHsnOut(BaseModel):
    hsn: str
    uqc: str
    rate: Decimal
    quantity: Decimal
    taxable_value: Decimal
    igst: Decimal
    cgst: Decimal
    sgst: Decimal
    cess: Decimal


class AnnualNotBuiltOut(BaseModel):
    tables: str
    reason: str


class AnnualWorksheetOut(BaseModel):
    mapping_status: Literal["provisional", "expert_confirmed", "ca_confirmed"]  # who has confirmed the table mapping
    builder_version: str
    lines: list[AnnualLineOut]
    hsn: list[AnnualHsnOut]  # Table 17, sorted by HSN, unit and rate
    held_taxable_value: Decimal  # this GSTIN's taxable sales in the filed returns: a hint for the turnover question
    gstr1_counted: int
    gstr3b_counted: int
    gstr3b_without_worksheet: list[str]  # GSTR-3B marked filed with no worksheet in Kartaa (period labels)
    not_built: list[AnnualNotBuiltOut]  # the tables Kartaa does not hold, to fill on the portal


class AnnualEventOut(BaseModel):
    seq: int
    kind: Literal["turnover_declared", "filed", "not_required", "reopened"]
    turnover_band: Literal["up_to_limit", "above_limit"] | None
    filed_on: date | None
    arn: str | None
    reason: str | None
    at: datetime


class AnnualFilesOut(BaseModel):
    """The year's uploaded files and what will happen to them (docs/ANNUAL_RETURN.md section 8)."""

    count: int  # files uploaded in the year that Kartaa still stores
    keep: bool  # the business asked Kartaa to keep them
    delete_on: date | None  # the planned date; None while no outcome is recorded or the files are kept
    deleted: int  # files Kartaa has deleted for the year
    deleted_on: date | None


class AnnualKeepFilesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keep: bool


class AnnualYearDetailOut(AnnualYearOut):
    gstin: str
    exempt_limit: Decimal | None  # None: no turnover exemption is on file for this year
    exempt_limit_confirmed: bool  # true: read from the notification by the GST CA expert
    exempt_limit_source_url: str | None
    turnover_band: Literal["up_to_limit", "above_limit"] | None  # the owner's standing answer
    months: list[AnnualMonthOut]
    not_counted: list[str]  # what the worksheet leaves out, in the seller's words
    worksheet: AnnualWorksheetOut
    history: list[AnnualEventOut]  # every record for the year, oldest first
    files: AnnualFilesOut | None  # None while deleting files after the annual return is switched off


class AnnualTurnoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    band: Literal["up_to_limit", "above_limit"]


class AnnualFiledIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filed_on: date
    arn: Annotated[str, Field(max_length=64)]


class AnnualReopenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: Annotated[str, Field(max_length=2000)]


def _gstin(uow: BusinessUoW) -> str | None:
    profile = get_profile(uow.tx)
    return None if profile is None else profile.gstin


def _year(uow: BusinessUoW, fy: str, today: date) -> str:
    """The business's GSTIN, once the switch is on and `fy` is a year this business is shown; a 404 otherwise."""
    annual.require_enabled(uow, today)
    gstin = _gstin(uow)
    if gstin is None or not annual.known_year(uow.tx, gstin, fy, today):
        raise Deny("not_found")
    return gstin


def _outcome(st: annual.State) -> AnnualOutcomeOut | None:
    o = st.outcome
    if o is None:
        return None
    return AnnualOutcomeOut(kind=o.kind, filed_on=o.filed_on, arn=o.arn, recorded_at=o.at,
                      returns_not_counted=o.returns_not_counted or 0)  # fmt: skip


def _summary(uow: BusinessUoW, gstin: str, fy: str, today: date, ms: list[annual.Month], st: annual.State) -> dict:
    start, end = annual.year_of(fy)
    due = annual.due_date(uow.tx, fy, gstin)
    started = [m for m in ms if m.gstr1 != "upcoming"]
    return dict(
        fy=fy, year_start=start, year_end=end, year_over=today > end, due_date=due.date, due_date_confirmed=due.confirmed,
        due_date_source_url=due.source_url,
        returns_filed=sum((m.gstr1 == "filed") + (m.gstr3b == "filed") for m in started),
        returns_expected=len(started) + len(started), outcome=_outcome(st),
    )  # fmt: skip


def _detail(uow: BusinessUoW, gstin: str, fy: str, today: date) -> AnnualYearDetailOut:
    tx = uow.tx
    insts = annual.returns_of(tx, gstin, fy)
    ms = annual.months(insts, fy, today)
    st = annual.state(tx, gstin, fy)
    ws = annual.build(tx, insts)
    limit = annual.exempt_limit(tx, fy)
    confirmed, url = (False, None)
    if limit is not None:
        confirmed, url = provenance_on(tx, "annual.gstr9.exempt_turnover_limit", annual.year_of(fy)[0])
    files = None
    if annual_files.enabled(tx, today):
        p = annual_files.plan(tx, get_store(), uow.principal.business_id, gstin, fy, today)
        files = AnnualFilesOut(count=len(p.files), keep=p.keep, delete_on=p.delete_on, deleted=p.deleted,
                               deleted_on=p.deleted_on)  # fmt: skip
    return AnnualYearDetailOut(
        **_summary(uow, gstin, fy, today, ms, st), gstin=gstin, files=files, exempt_limit=limit, exempt_limit_confirmed=confirmed,
        exempt_limit_source_url=url or None,
        turnover_band=None if st.turnover is None else st.turnover.turnover_band,
        months=[AnnualMonthOut(month=m.start, label=m.start.strftime("%b %Y"), gstr1=m.gstr1, gstr3b=m.gstr3b,
                         iff_filed=m.iff_filed) for m in ms],
        not_counted=annual.not_counted(ms),
        worksheet=AnnualWorksheetOut(
            mapping_status=annual.MAPPING_STATUS, builder_version=annual.BUILDER_VERSION,
            lines=[AnnualLineOut(code=ln.code, label=ln.label, source=ln.source, returns=ln.returns,
                           taxable_value=ln.amounts.taxable_value if ln.has_taxable_value else None,
                           igst=ln.amounts.igst, cgst=ln.amounts.cgst, sgst=ln.amounts.sgst, cess=ln.amounts.cess)
                   for ln in ws.lines],
            hsn=[AnnualHsnOut(hsn=h.hsn, uqc=h.uqc, rate=h.rate, quantity=h.quantity, taxable_value=h.amounts.taxable_value,
                        igst=h.amounts.igst, cgst=h.amounts.cgst, sgst=h.amounts.sgst, cess=h.amounts.cess)
                 for h in ws.hsn],
            held_taxable_value=ws.held_taxable_value, gstr1_counted=ws.gstr1_counted, gstr3b_counted=ws.gstr3b_counted,
            gstr3b_without_worksheet=list(ws.gstr3b_without_worksheet),
            not_built=[AnnualNotBuiltOut(tables=t, reason=r) for t, r in annual.NOT_BUILT],
        ),
        history=[AnnualEventOut(seq=e.seq, kind=e.kind, turnover_band=e.turnover_band, filed_on=e.filed_on, arn=e.arn,
                          reason=e.reason, at=e.at) for e in st.history],
    )  # fmt: skip


@router.get("", dependencies=PREPARE)
def list_years(uow: BusinessUoW, clock: Today) -> AnnualYearsOut:
    """The financial years with their due dates, how many of the year's returns are filed in Kartaa, and the outcome."""
    today = clock.today()
    annual.require_enabled(uow, today)
    gstin = _gstin(uow)
    if gstin is None:
        return AnnualYearsOut(gstin=None, years=[])
    out = []
    for fy in annual.years(uow.tx, gstin, today):
        ms = annual.months(annual.returns_of(uow.tx, gstin, fy), fy, today)
        out.append(AnnualYearOut(**_summary(uow, gstin, fy, today, ms, annual.state(uow.tx, gstin, fy))))
    return AnnualYearsOut(gstin=gstin, years=out)


@router.get("/{fy}", dependencies=PREPARE)
def get_year(fy: str, uow: BusinessUoW, clock: Today) -> AnnualYearDetailOut:
    """One year: the turnover question, the twelve months, the worksheet from the filed returns, and the history."""
    today = clock.today()
    return _detail(uow, _year(uow, fy, today), fy, today)


class AnnualExcelOut(BaseModel):
    url: str  # a link that works for 60 seconds
    name: str


@router.get("/{fy}/excel", dependencies=PREPARE)
def worksheet_excel(fy: str, uow: BusinessUoW, clock: Today) -> AnnualExcelOut:
    """The year's worksheet as it is now, as an Excel file stored with the exports and given as a 60-second link."""
    today = clock.today()
    gstin = _year(uow, fy, today)
    insts = annual.returns_of(uow.tx, gstin, fy)
    data = annual_excel.render(annual_excel.AnnualSheet(
        gstin=gstin, fy=fy, generated_at=f"{clock.now():%d %b %Y %H:%M} UTC", mapping_status=annual.MAPPING_STATUS,
        worksheet=annual.build(uow.tx, insts), not_counted=tuple(annual.not_counted(annual.months(insts, fy, today))),
    ))  # fmt: skip
    business = uow.principal.business_id
    # One object per GSTIN and year, replaced by each download: the file is a view of the records, not a record.
    key = key_for(business, "exports", uuid.uuid5(uuid.NAMESPACE_URL, f"kartaa:annual-return:{gstin}:{fy}"),
                  "gstr9-worksheet.xlsx")  # fmt: skip
    store = get_store()
    store.put(business, key, data, XLSX)
    name = f"GSTR9_worksheet_{gstin}_{fy}.xlsx"
    return AnnualExcelOut(url=store.presign_get(business, key, download_name=name), name=name)


@router.post("/{fy}/turnover", dependencies=LOCK)
def declare_turnover(fy: str, body: AnnualTurnoverIn, uow: BusinessUoW, clock: Today) -> AnnualYearDetailOut:
    """The owner's own answer: total turnover up to the exemption limit, or above it. 409 `year_not_over`,
    `no_exemption` (no limit on file for the year) or `outcome_recorded`. The same answer again writes nothing."""
    today = clock.today()
    gstin = _year(uow, fy, today)
    annual.declare_turnover(uow, gstin, fy, body.band, today)
    return _detail(uow, gstin, fy, today)


@router.post("/{fy}/filed", dependencies=LOCK)
def mark_filed(fy: str, body: AnnualFiledIn, uow: BusinessUoW, clock: Today) -> AnnualYearDetailOut:
    """The business filed GSTR-9 on the portal. 409 `year_not_over` or `outcome_recorded`; the date must be after the
    year ends and not in the future. Returns of the year not marked filed in Kartaa do not stop it: they are counted."""
    today = clock.today()
    gstin = _year(uow, fy, today)
    annual.record_filed(uow, gstin, fy, body.filed_on, body.arn, today)
    return _detail(uow, gstin, fy, today)


@router.post("/{fy}/not-required", dependencies=LOCK)
def mark_not_required(fy: str, uow: BusinessUoW, clock: Today) -> AnnualYearDetailOut:
    """The business need not file: only on its standing answer that turnover was up to the limit (409
    `turnover_not_declared` otherwise)."""
    today = clock.today()
    gstin = _year(uow, fy, today)
    annual.record_not_required(uow, gstin, fy, today)
    return _detail(uow, gstin, fy, today)


@router.post("/{fy}/reopen", dependencies=UNLOCK)
def reopen(fy: str, body: AnnualReopenIn, uow: BusinessUoW, clock: Today) -> AnnualYearDetailOut:
    """Undo the recorded outcome, with a reason. Both records stay in the history. 409 `no_outcome`."""
    today = clock.today()
    gstin = _year(uow, fy, today)
    annual.reopen(uow, gstin, fy, body.reason)
    return _detail(uow, gstin, fy, today)


@router.post("/{fy}/keep-files", dependencies=LOCK)
def keep_files(fy: str, body: AnnualKeepFilesIn, uow: BusinessUoW, clock: Today) -> AnnualYearDetailOut:
    """Ask Kartaa to keep the year's uploaded files, or allow deletion again (which starts the wait and the warning
    emails afresh). 404 while deleting files after the annual return is switched off."""
    today = clock.today()
    gstin = _year(uow, fy, today)
    annual_files.require_enabled(uow, today)
    annual_files.set_keep(uow, gstin, fy, body.keep, today)
    return _detail(uow, gstin, fy, today)
