"""/api/v1/staff/metrics (D-194): the team's metrics dashboards. Counts for a date range, compared with the period
before it, and the list of businesses behind any number.

Both routes need a role that covers customer numbers (owner, marketing, product). Business names are shown to all of
them (Pankaj, 2026-12-26). The owner's email only to a role that also covers email lists (owner, marketing), and
opening a list that holds emails is recorded on the caller's own audit log, as the Customers email list is.
"""

from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from platform_common import audit
from platform_common.clock import Clock, get_clock
from platform_common.errors import Invalid

from .api_auth import error_responses
from .service import metrics as m
from .staff import StaffNumbersUoW, may

router = APIRouter(prefix="/staff/metrics", tags=["staff"])

Group = Literal["invoices", "gst", "both", "not_set_up", "no_business"]
Device = Literal["computer_browser", "phone_browser", "installed", "android_app"]
Market = Literal["amazon", "flipkart", "meesho"]
Metric = Literal[
    "active_businesses", "new_signups", "new_businesses", "active_people", "invoices", "returns_prepared",
    "funnel.signed_up", "funnel.added_business", "funnel.first_value", "funnel.prepared", "funnel.filed",
    "device.computer_browser", "device.phone_browser", "device.installed", "device.android_app",
]
LIST_LIMIT = 500


class Period(BaseModel):
    start: date
    end: date  # excluded


class Kpi(BaseModel):
    key: str
    label: str
    count: int
    before: int | None  # the same count in the period before, when comparing


class DayCount(BaseModel):
    day: date
    businesses: int


class Step(BaseModel):
    key: str
    label: str
    people: int


class DeviceCount(BaseModel):
    channel: Device
    people: int


class Metrics(BaseModel):
    period: Period
    previous: Period | None
    kpis: list[Kpi]
    daily: list[DayCount]
    funnel: list[Step]
    devices: list[DeviceCount]
    can_see_emails: bool


class ListRow(BaseModel):
    business_name: str | None  # None: the person has no business yet
    signed_up: date
    group: Group
    devices: list[Device]
    last_active: datetime | None
    email: str | None  # only for a role that covers email lists


class MetricList(BaseModel):
    metric: Metric
    found: int  # how many the number counted; rows holds at most LIST_LIMIT of them
    rows: list[ListRow]  # at most LIST_LIMIT, most recently active first
    emails_shown: bool


def _period(start: date | None, end: date | None, clock: Clock) -> tuple[date, date]:
    end = end or clock.today() + timedelta(days=1)
    start = start or end - timedelta(days=30)
    if end <= start or (end - start).days > m.MAX_DAYS:
        raise Invalid("range_invalid", "the date range is not valid", field="start", fix=f"Pick a start before the end, at most {m.MAX_DAYS} days apart.")
    return start, end


def _filters(group: Group | None, device: Device | None, market: Market | None, cohort: str | None) -> m.Filters:
    if cohort is not None and not (len(cohort) == 7 and cohort[4] == "-" and cohort.replace("-", "").isdigit()):
        raise Invalid("cohort_invalid", "the sign-up month is not valid", field="cohort", fix="Use a month as YYYY-MM.")
    return m.Filters(group=group, device=device, market=market, cohort=cohort)


Start = Annotated[date | None, Query()]
End = Annotated[date | None, Query()]
GroupQ = Annotated[Group | None, Query()]
DeviceQ = Annotated[Device | None, Query()]
MarketQ = Annotated[Market | None, Query()]
CohortQ = Annotated[str | None, Query(max_length=7)]


@router.get("", response_model=Metrics, responses=error_responses(404, 422))
def metrics(
    uow: StaffNumbersUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    start: Start = None,
    end: End = None,
    group: GroupQ = None,
    device: DeviceQ = None,
    market: MarketQ = None,
    cohort: CohortQ = None,
    compare: Annotated[bool, Query()] = True,
):
    start, end = _period(start, end, clock)
    f = _filters(group, device, market, cohort)
    rows = m.keep(m.fetch(uow, start, end), f)
    before = None
    if compare:
        ps, pe = m.previous(start, end)
        before = (ps, pe, m.keep(m.fetch(uow, ps, pe), f))
    return Metrics(
        period=Period(start=start, end=end),
        previous=Period(start=before[0], end=before[1]) if before else None,
        kpis=[
            Kpi(key=k, label=label, count=m.value(rows, k, start, end),
                before=m.value(before[2], k, before[0], before[1]) if before else None)
            for k, label in m.KPIS
        ],
        daily=[DayCount(day=d, businesses=n) for d, n in m.daily(rows, start, end)],
        funnel=[Step(key=k, label=label, people=m.value(rows, f"funnel.{k}", start, end)) for k, label in m.FUNNEL],
        devices=[DeviceCount(channel=c, people=m.value(rows, f"device.{c}", start, end)) for c in m.CHANNELS],
        can_see_emails=may(uow, "emails"),
    )


@router.get("/list", response_model=MetricList, responses=error_responses(404, 422))
def metric_list(
    uow: StaffNumbersUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    response: Response,
    metric: Annotated[Metric, Query()],
    start: Start = None,
    end: End = None,
    group: GroupQ = None,
    device: DeviceQ = None,
    market: MarketQ = None,
    cohort: CohortQ = None,
):
    start, end = _period(start, end, clock)
    f = _filters(group, device, market, cohort)
    found = m.members(m.keep(m.fetch(uow, start, end), f), metric, start, end)
    found.sort(key=lambda r: (r.last_active_at is None, -(r.last_active_at.timestamp() if r.last_active_at else 0)))
    shown = found[:LIST_LIMIT]
    emails = any(r.email for r in shown)
    if emails:
        audit.record(uow, "staff.emails_viewed", "user", uow.principal.user_id,
                     data={"metric": metric, "count": sum(1 for r in shown if r.email)}, user_level=True)
    response.headers["Cache-Control"] = "no-store"
    return MetricList(
        metric=metric,
        found=len(found),
        rows=[
            ListRow(business_name=r.business_name, signed_up=r.signed_up_at.astimezone(m.IST).date(), group=r.kind,
                    devices=[c for c in m.CHANNELS if c in r.channels], last_active=r.last_active_at, email=r.email)
            for r in shown
        ],
        emails_shown=emails,
    )
