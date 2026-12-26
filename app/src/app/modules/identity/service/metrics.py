"""The team metrics dashboards (D-194): counts, comparisons and customer lists from identity.auth_metrics_rows.

The database function returns one row per customer and business they own, for one date range, and only to a role
that covers customer numbers. Everything here is plain counting over those rows, so the filters and the lists behind
each number always agree: a list is exactly the rows a number counted.
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import text

IST = timezone(timedelta(hours=5, minutes=30))
MAX_DAYS = 400

KPIS: tuple[tuple[str, str], ...] = (
    ("active_businesses", "Active businesses"),
    ("new_signups", "New sign-ups"),
    ("new_businesses", "New businesses"),
    ("active_people", "People active"),
    ("invoices", "Invoices issued"),
    ("returns_prepared", "Returns prepared"),
)
FUNNEL: tuple[tuple[str, str], ...] = (
    ("signed_up", "Signed up"),
    ("added_business", "Added a business"),
    ("first_value", "First invoice or upload"),
    ("prepared", "Prepared a return"),
    ("filed", "Marked a return filed"),
)
CHANNELS = ("computer_browser", "phone_browser", "installed", "android_app")
METRICS = {k for k, _ in KPIS} | {f"funnel.{k}" for k, _ in FUNNEL} | {f"device.{c}" for c in CHANNELS}


@dataclass(frozen=True)
class Filters:
    group: str | None = None  # invoices | gst | both | not_set_up | no_business
    device: str | None = None  # one of CHANNELS
    market: str | None = None  # amazon | flipkart | meesho
    cohort: str | None = None  # sign-up month, YYYY-MM


@dataclass(frozen=True)
class Row:
    user_id: object
    business_id: object | None
    business_name: str | None
    kind: str
    email: str | None
    signed_up_at: datetime
    business_created_at: datetime | None
    last_active_at: datetime | None
    markets: tuple[str, ...]
    channels: tuple[str, ...]
    active_days: tuple[date, ...]
    invoices: int
    returns_prepared: int
    first_value_at: datetime | None
    first_prepared_at: datetime | None
    first_filed_at: datetime | None


def previous(start: date, end: date) -> tuple[date, date]:
    """The period of the same length just before [start, end)."""
    return start - (end - start), start


def fetch(uow, start: date, end: date) -> list[Row]:
    result = uow.tx.execute(text("select * from identity.auth_metrics_rows(:f, :t)"), {"f": start, "t": end}).all()
    return [
        Row(
            user_id=r.user_id, business_id=r.business_id, business_name=r.business_name, kind=r.kind, email=r.email,
            signed_up_at=r.signed_up_at, business_created_at=r.business_created_at, last_active_at=r.last_active_at,
            markets=tuple(r.markets or ()), channels=tuple(r.channels or ()), active_days=tuple(r.active_days or ()),
            invoices=int(r.invoices), returns_prepared=int(r.returns_prepared), first_value_at=r.first_value_at,
            first_prepared_at=r.first_prepared_at, first_filed_at=r.first_filed_at,
        )
        for r in result
    ]


def _day(at: datetime | None) -> date | None:
    return at.astimezone(IST).date() if at else None


def _in(at: datetime | None, start: date, end: date) -> bool:
    d = _day(at)
    return d is not None and start <= d < end


def keep(rows: list[Row], f: Filters) -> list[Row]:
    out = []
    for r in rows:
        if f.group and r.kind != f.group:
            continue
        if f.device and f.device not in r.channels:
            continue
        if f.market and f.market not in r.markets:
            continue
        if f.cohort and r.signed_up_at.astimezone(IST).strftime("%Y-%m") != f.cohort:
            continue
        out.append(r)
    return out


def members(rows: list[Row], metric: str, start: date, end: date) -> list[Row]:
    """The rows one number counts. People metrics keep one row per person (their first business, if any)."""
    biz = [r for r in rows if r.business_id is not None]
    if metric == "active_businesses":
        return [r for r in biz if r.active_days]
    if metric == "new_businesses":
        return [r for r in biz if _in(r.business_created_at, start, end)]
    if metric == "invoices":
        return [r for r in biz if r.invoices > 0]
    if metric == "returns_prepared":
        return [r for r in biz if r.returns_prepared > 0]
    if metric == "new_signups":
        return _people([r for r in rows if _in(r.signed_up_at, start, end)])
    if metric == "active_people":
        return _people([r for r in rows if r.active_days])
    if metric.startswith("funnel."):
        cohort = [r for r in rows if _in(r.signed_up_at, start, end)]
        step = metric.removeprefix("funnel.")
        test = {
            "signed_up": lambda r: True,
            "added_business": lambda r: r.business_id is not None,
            "first_value": lambda r: r.first_value_at is not None,
            "prepared": lambda r: r.first_prepared_at is not None,
            "filed": lambda r: r.first_filed_at is not None,
        }[step]
        return _people([r for r in cohort if test(r)])
    if metric.startswith("device."):
        channel = metric.removeprefix("device.")
        return _people([r for r in rows if channel in r.channels])
    raise ValueError(metric)


def _people(rows: list[Row]) -> list[Row]:
    """One row per person: the one with a business first, then the earliest business."""
    best: dict[object, Row] = {}
    for r in rows:
        cur = best.get(r.user_id)
        key = (r.business_id is None, r.business_created_at or r.signed_up_at)
        if cur is None or key < (cur.business_id is None, cur.business_created_at or cur.signed_up_at):
            best[r.user_id] = r
    return list(best.values())


def value(rows: list[Row], metric: str, start: date, end: date) -> int:
    found = members(rows, metric, start, end)
    if metric == "invoices":
        return sum(r.invoices for r in found)
    if metric == "returns_prepared":
        return sum(r.returns_prepared for r in found)
    return len(found)


def daily(rows: list[Row], start: date, end: date) -> list[tuple[date, int]]:
    per: dict[date, set] = defaultdict(set)
    for r in rows:
        if r.business_id is not None:
            for d in r.active_days:
                per[d].add(r.business_id)
    days = (end - start).days
    return [(start + timedelta(n), len(per[start + timedelta(n)])) for n in range(days)]
