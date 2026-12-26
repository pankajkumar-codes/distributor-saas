"""The team metrics dashboards (D-196): counts, comparisons and customer lists from identity.auth_metrics_rows.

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
# Feature use: which kinds of activity-log action count as using a feature. Names only; nothing inside the action.
FEATURES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("invoices", "Made invoices", ("draft.created", "document.pdf_requested", "invoice.cancelled")),
    ("marketplace", "Uploaded marketplace reports", ("imports.bundle_upload", "imports.upload_received")),
    ("own_invoices", "Uploaded outside sales invoices", ("imports.own_ai_file_received",)),
    ("purchases", "Uploaded purchase bills", ("imports.purchase_file_received",)),
    ("gstr2b", "Uploaded GSTR-2B", ("imports.gstr2b_file_received",)),
    ("payouts", "Uploaded marketplace payouts", ("imports.payout_file_received",)),
    ("returns", "Made return files", ("filing.period_files_made", "filing.exported")),
    ("filed", "Marked a return filed", ("returns.filed", "returns.filed_outside")),
    ("payments", "Recorded payments", ("payment.recorded",)),
    ("stock", "Changed stock", ("stock.received", "stock.adjusted", "stock.opening_set", "stock.reversed")),
    ("customers", "Added customers", ("customer.created",)),
    ("products", "Added products", ("product.created",)),
    ("team", "Invited team members", ("member.invite",)),
    ("support_access", "Gave support access", ("support.grant",)),
)
SEGMENTS: tuple[tuple[str, str, str], ...] = (
    ("went_quiet", "Went quiet", "Had a business and did something before, but nothing in the last 14 days"),
    ("stuck_after_setup", "Stuck after setup", "Business added 3 or more days ago, no invoice or upload yet"),
    ("no_business", "Signed up, no business", "Created a login a day or more ago, never added a business"),
    ("never_prepared", "Never prepared a return", "Made an invoice or uploaded a file, never made return files"),
    ("closing", "Closing their business", "Started closing; inside the 30 days before erasing"),
)
METRICS = (
    {k for k, _ in KPIS}
    | {f"funnel.{k}" for k, _ in FUNNEL}
    | {f"device.{c}" for c in CHANNELS}
    | {f"feature.{k}" for k, _, _ in FEATURES}
    | {f"segment.{k}" for k, _, _ in SEGMENTS}
    | {"tips.agreed"}
)
# Where a yes to tips and offers was given (identity.consents.source, D-192).
TIPS_SOURCES: tuple[tuple[str, str], ...] = (
    ("signup", "At sign-up"),
    ("settings", "In Settings"),
    ("ask", "When asked inside Kartaa"),
)


@dataclass(frozen=True)
class Filters:
    group: str | None = None  # invoices | gst | both | not_set_up | no_business
    device: str | None = None  # one of CHANNELS
    market: str | None = None  # amazon | flipkart | meesho
    cohort: str | None = None  # sign-up month, YYYY-MM
    tips: str | None = None  # yes | no: has agreed to tips and offers now (identity.users.tips_opt_in)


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
    status: str | None = None
    actions: tuple[str, ...] = ()
    active_months: tuple[date, ...] = ()
    source_known: bool = False
    source: str | None = None
    medium: str | None = None
    campaign: str | None = None
    referrer: str | None = None
    start: str | None = None
    tips: bool = False  # identity.users.tips_opt_in, the only thing a tips-and-offers list may go by
    tips_source: str | None = None  # where the newest yes was given, when tips is on


def previous(start: date, end: date) -> tuple[date, date]:
    """The period of the same length just before [start, end)."""
    return start - (end - start), start


def fetch(uow, start: date, end: date) -> list[Row]:
    result = uow.tx.execute(text("select * from identity.auth_metrics_rows(:f, :t)"), {"f": start, "t": end}).all()
    tips = {t.user_id: (bool(t.tips_opt_in), t.source)
            for t in uow.tx.execute(text("select * from identity.auth_metrics_tips()")).all()}
    return [
        Row(
            user_id=r.user_id, business_id=r.business_id, business_name=r.business_name, kind=r.kind, email=r.email,
            signed_up_at=r.signed_up_at, business_created_at=r.business_created_at, last_active_at=r.last_active_at,
            markets=tuple(r.markets or ()), channels=tuple(r.channels or ()), active_days=tuple(r.active_days or ()),
            invoices=int(r.invoices), returns_prepared=int(r.returns_prepared), first_value_at=r.first_value_at,
            first_prepared_at=r.first_prepared_at, first_filed_at=r.first_filed_at, status=r.status,
            actions=tuple(r.actions or ()), active_months=tuple(r.active_months or ()), source_known=bool(r.source_known),
            source=r.source, medium=r.medium, campaign=r.campaign, referrer=r.referrer, start=r.start,
            tips=tips.get(r.user_id, (False, None))[0], tips_source=tips.get(r.user_id, (False, None))[1],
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
        if f.tips and r.tips != (f.tips == "yes"):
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
    if metric.startswith("feature."):
        actions = next(a for k, _, a in FEATURES if k == metric.removeprefix("feature."))
        if metric == "feature.invoices":
            return [r for r in biz if r.invoices > 0 or any(x in actions for x in r.actions)]
        return [r for r in biz if any(x in actions for x in r.actions)]
    if metric.startswith("segment."):
        return segment(rows, metric.removeprefix("segment."), end)
    if metric == "tips.agreed":
        return _people([r for r in rows if r.tips])
    raise ValueError(metric)


def tips_by_source(rows: list[Row]) -> list[tuple[str, int]]:
    """People who have agreed to tips and offers now, by where they said yes (a source per TIPS_SOURCES)."""
    agreed = members(rows, "tips.agreed", date.min, date.max)
    return [(k, sum(1 for r in agreed if r.tips_source == k)) for k, _ in TIPS_SOURCES]


def segment(rows: list[Row], key: str, end: date) -> list[Row]:
    """Who is in a segment as of the end of the range (end excluded, so 'today' for the default range)."""
    biz = [r for r in rows if r.business_id is not None]
    days_before = lambda at: (end - at.astimezone(IST).date()).days if at else None  # noqa: E731
    if key == "went_quiet":
        return [r for r in biz if r.last_active_at and (days_before(r.last_active_at) or 0) > 14
                and (days_before(r.business_created_at) or 0) > 14]
    if key == "stuck_after_setup":
        return [r for r in biz if r.first_value_at is None and (days_before(r.business_created_at) or 0) >= 3]
    if key == "no_business":
        return [r for r in rows if r.business_id is None and (days_before(r.signed_up_at) or 0) >= 1]
    if key == "never_prepared":
        return [r for r in biz if r.first_value_at is not None and r.first_prepared_at is None]
    if key == "closing":
        return [r for r in biz if r.status == "closing"]
    raise ValueError(key)


def retention(rows: list[Row], end: date, months: int = 12) -> list[tuple[str, int, list[int | None]]]:
    """Per sign-up month (newest first, the last `months`): how many signed up, and the percentage of them active in
    their first month (0) and each month after, up to the month `end` falls in (None after that)."""
    last = (end - timedelta(days=1)).replace(day=1)
    active: dict[object, set[date]] = defaultdict(set)
    joined: dict[object, date] = {}
    for r in rows:
        active[r.user_id].update(r.active_months)
        joined[r.user_id] = r.signed_up_at.astimezone(IST).date().replace(day=1)
    out = []
    for n in range(months):
        y, mo = divmod(last.year * 12 + last.month - 1 - n, 12)
        month = date(y, mo + 1, 1)
        cohort = [u for u, j in joined.items() if j == month]
        cells: list[int | None] = []
        for k in range(months):
            yy, mm = divmod(month.year * 12 + month.month - 1 + k, 12)
            at = date(yy, mm + 1, 1)
            if at > last:
                break
            cells.append(round(100 * sum(1 for u in cohort if at in active[u]) / len(cohort)) if cohort else None)
        out.append((month.strftime("%Y-%m"), len(cohort), cells))
    return out


def source_label(r: Row) -> str:
    if not r.source_known:
        return "Not recorded (signed up before this was kept)"
    if r.source:
        return r.source + (f" / {r.medium}" if r.medium else "")
    if r.referrer:
        return r.referrer
    return "Direct or unknown"


def acquisition(rows: list[Row], start: date, end: date) -> list[tuple[str, int, int, int]]:
    """Sign-ups in the range by where they came from: (source, signed up, added a business, first invoice or upload)."""
    people = _people([r for r in rows if _in(r.signed_up_at, start, end)])
    has_biz = {r.user_id for r in rows if r.business_id is not None}
    has_value = {r.user_id for r in rows if r.first_value_at is not None}
    per: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])
    for r in people:
        c = per[source_label(r)]
        c[0] += 1
        c[1] += r.user_id in has_biz
        c[2] += r.user_id in has_value
    return sorted(((k, *v) for k, v in per.items()), key=lambda x: (-x[1], x[0]))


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
