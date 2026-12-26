"""/api/v1/staff/metrics (D-196): the team's metrics dashboards. Counts for a date range, compared with the period
before it, and the list of businesses behind any number.

Both routes need a role that covers customer numbers (owner, marketing, product). Business names are shown to all of
them (Pankaj, 2026-12-26). The owner's email only to a role that also covers email lists (owner, marketing), and
every list opening is recorded on the caller's own audit log (staff.customers_listed), and one that holds emails also
as staff.emails_viewed, as the Customers email list is.
"""

from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from platform_common import audit
from platform_common.clock import Clock, get_clock
from platform_common.errors import Invalid

from .api_auth import error_responses
from .service import metrics as m
from .staff import StaffNumbersUoW, may
from platform_common.errors import Deny
from platform_common.uow import MeUoW
from sqlalchemy import text

router = APIRouter(prefix="/staff/metrics", tags=["staff"])

Group = Literal["invoices", "gst", "both", "not_set_up", "no_business"]
Device = Literal["computer_browser", "phone_browser", "installed", "android_app"]
Market = Literal["amazon", "flipkart", "meesho"]
Metric = Literal[
    "active_businesses", "new_signups", "new_businesses", "active_people", "invoices", "returns_prepared",
    "funnel.signed_up", "funnel.added_business", "funnel.first_value", "funnel.prepared", "funnel.filed",
    "device.computer_browser", "device.phone_browser", "device.installed", "device.android_app",
    "feature.invoices", "feature.marketplace", "feature.own_invoices", "feature.purchases", "feature.gstr2b",
    "feature.payouts", "feature.returns", "feature.filed", "feature.payments", "feature.stock", "feature.customers",
    "feature.products", "feature.team", "feature.support_access",
    "segment.went_quiet", "segment.stuck_after_setup", "segment.no_business", "segment.never_prepared",
    "segment.closing", "tips.agreed",
]
Tips = Literal["yes", "no"]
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


class FeatureCount(BaseModel):
    key: str
    label: str
    businesses: int
    before: int | None


class SegmentCount(BaseModel):
    key: str
    label: str
    hint: str
    count: int


class Cohort(BaseModel):
    month: str  # sign-up month, YYYY-MM
    people: int
    active_pct: list[int | None]  # month 0 (the sign-up month), 1, 2 ... up to the range's last month


class SourceCount(BaseModel):
    source: str
    signed_up: int
    added_business: int
    reached_first_invoice_or_upload: int


class KeyCount(BaseModel):
    key: str
    count: int


class Acquisition(BaseModel):
    sources: list[SourceCount]
    visits_by_page: list[KeyCount]
    visits_by_site: list[KeyCount]  # '' = no sending site (typed in, bookmark, or our own pages)
    visits_by_device: list[KeyCount]
    codes_sent: int


class TipsCount(BaseModel):
    agreed: int  # people who have agreed to tips and offers now (identity.users.tips_opt_in)
    by_source: list[KeyCount]  # where their newest yes was given: signup | settings | ask


class Metrics(BaseModel):
    period: Period
    previous: Period | None
    kpis: list[Kpi]
    daily: list[DayCount]
    funnel: list[Step]
    devices: list[DeviceCount]
    features: list[FeatureCount]
    segments: list[SegmentCount]
    retention: list[Cohort]
    acquisition: Acquisition
    tips: TipsCount
    can_see_emails: bool


def _hours(value: Decimal | None) -> str | None:
    """Median hours as text with one decimal (no binary floats in our responses)."""
    return None if value is None else str(Decimal(value).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))


class SupportTopic(BaseModel):
    topic: str
    label: str
    opened: int
    closed: int
    open_now: int
    median_hours_to_reply: str | None  # one decimal, for display, e.g. "4.5"


class SupportMetrics(BaseModel):
    period: Period
    topics: list[SupportTopic]


class ListRow(BaseModel):
    business_name: str | None  # None: the person has no business yet
    signed_up: date
    group: Group
    devices: list[Device]
    last_active: datetime | None
    email: str | None  # only for a role that covers email lists
    tips: bool  # has agreed to tips and offers: only these emails may get tips and offers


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


def _filters(group: Group | None, device: Device | None, market: Market | None, cohort: str | None,
             tips: Tips | None = None) -> m.Filters:
    if cohort is not None and not (len(cohort) == 7 and cohort[4] == "-" and cohort.replace("-", "").isdigit()):
        raise Invalid("cohort_invalid", "the sign-up month is not valid", field="cohort", fix="Use a month as YYYY-MM.")
    return m.Filters(group=group, device=device, market=market, cohort=cohort, tips=tips)


Start = Annotated[date | None, Query()]
End = Annotated[date | None, Query()]
GroupQ = Annotated[Group | None, Query()]
DeviceQ = Annotated[Device | None, Query()]
MarketQ = Annotated[Market | None, Query()]
CohortQ = Annotated[str | None, Query(max_length=7)]
TipsQ = Annotated[Tips | None, Query()]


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
    tips: TipsQ = None,
    compare: Annotated[bool, Query()] = True,
):
    start, end = _period(start, end, clock)
    f = _filters(group, device, market, cohort, tips)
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
        features=[
            FeatureCount(key=k, label=label, businesses=m.value(rows, f"feature.{k}", start, end),
                         before=m.value(before[2], f"feature.{k}", before[0], before[1]) if before else None)
            for k, label, _ in m.FEATURES
        ],
        segments=[
            SegmentCount(key=k, label=label, hint=hint, count=m.value(rows, f"segment.{k}", start, end))
            for k, label, hint in m.SEGMENTS
        ],
        retention=[Cohort(month=mo, people=n, active_pct=cells) for mo, n, cells in m.retention(rows, end)],
        acquisition=_acquisition(uow, rows, start, end),
        tips=TipsCount(agreed=m.value(rows, "tips.agreed", start, end),
                       by_source=[KeyCount(key=k, count=n) for k, n in m.tips_by_source(rows)]),
        can_see_emails=may(uow, "emails"),
    )


def _acquisition(uow, rows: list[m.Row], start: date, end: date) -> Acquisition:
    counts = uow.tx.execute(
        text("select kind, key, n from identity.auth_metrics_counts(:f, :t)"), {"f": start, "t": end}
    ).all()
    pick = lambda kind: sorted(  # noqa: E731
        (KeyCount(key=c.key, count=int(c.n)) for c in counts if c.kind == kind), key=lambda x: (-x.count, x.key)
    )
    return Acquisition(
        sources=[SourceCount(source=s, signed_up=a, added_business=b, reached_first_invoice_or_upload=c) for s, a, b, c in m.acquisition(rows, start, end)],
        visits_by_page=pick("page"),
        visits_by_site=pick("referrer")[:20],
        visits_by_device=pick("device"),
        codes_sent=sum(c.count for c in pick("step") if c.key == "code_sent"),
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
    tips: TipsQ = None,
):
    start, end = _period(start, end, clock)
    f = _filters(group, device, market, cohort, tips)
    found = m.members(m.keep(m.fetch(uow, start, end), f), metric, start, end)
    found.sort(key=lambda r: (r.last_active_at is None, -(r.last_active_at.timestamp() if r.last_active_at else 0)))
    shown = found[:LIST_LIMIT]
    emails = any(r.email for r in shown)
    # Every list names customers' businesses, so every opening is on the caller's own log (metric and count, no names).
    audit.record(uow, "staff.customers_listed", "user", uow.principal.user_id,
                 data={"metric": metric, "count": len(shown)}, user_level=True)
    if emails:
        audit.record(uow, "staff.emails_viewed", "user", uow.principal.user_id,
                     data={"metric": metric, "count": sum(1 for r in shown if r.email)}, user_level=True)
    response.headers["Cache-Control"] = "no-store"
    return MetricList(
        metric=metric,
        found=len(found),
        rows=[
            ListRow(business_name=r.business_name, signed_up=r.signed_up_at.astimezone(m.IST).date(), group=r.kind,
                    devices=[c for c in m.CHANNELS if c in r.channels], last_active=r.last_active_at, email=r.email,
                    tips=r.tips)
            for r in shown
        ],
        emails_shown=emails,
    )


@router.get("/support", response_model=SupportMetrics, responses=error_responses(404, 422))
def support_metrics(
    uow: MeUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    start: Start = None,
    end: End = None,
):
    """Support requests by topic: for the numbers roles and for support (who sees only this part of Metrics)."""
    if not (may(uow, "numbers") or may(uow, "support")):
        raise Deny("not_found")
    start, end = _period(start, end, clock)
    rows = uow.tx.execute(
        text("select * from identity.auth_metrics_support(:f, :t)"), {"f": start, "t": end}
    ).all()
    return SupportMetrics(
        period=Period(start=start, end=end),
        topics=[
            SupportTopic(topic=r.category, label=r.category_label, opened=int(r.opened), closed=int(r.closed),
                         open_now=int(r.open_now),
                         median_hours_to_reply=_hours(r.median_hours_to_reply))
            for r in rows
        ],
    )
