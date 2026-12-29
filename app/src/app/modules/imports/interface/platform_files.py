"""Which marketplace files a period still lacks (R3-M4), for the filing gate.

A platform's month is covered when every report type its readers need has been received (the coverage view), or when the
business has said the platform had no sales that month ("none this month"). Nothing here changes data."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import text
from sqlalchemy.orm import Session

from platform_common.uow import UnitOfWork

from .. import confirm, coverage, summaries


def missing_platform_months(uow: UnitOfWork, platforms: Sequence[str], months: Sequence[date]) -> dict[str, list[str]]:
    """For each platform with a month not covered, the months (as 'YYYY-MM') still missing. A platform fully covered is left out."""
    if not platforms or not months:
        return {}
    wanted = sorted({f"{m:%Y-%m}" for m in months})
    first, last = date.fromisoformat(wanted[0] + "-01"), max(months)
    complete = {(m.month, p.marketplace) for m in coverage.coverage(uow, first, last) for p in m.marketplaces if p.complete}
    none = {(f"{month:%Y-%m}", section) for section, month in confirm.list_none_this_month(uow)}
    out: dict[str, list[str]] = {}
    for platform in platforms:
        gaps = [m for m in wanted if (m, platform) not in complete and (m, platform) not in none]
        if gaps:
            out[platform] = gaps
    return out


@dataclass(frozen=True)
class ReportGap:
    platform: str
    month: str  # YYYY-MM
    reports: tuple[str, ...]  # the report types not in; empty when no report of this platform is in at all
    not_added: bool  # the reports are uploaded, but not added to the returns yet


def platform_report_gaps(tx: Session, platforms: Sequence[str], months: Sequence[date]) -> list[ReportGap]:
    """#909: each marketplace report a period still lacks, for the bound business. A platform is looked at when the
    business sells on it (`platforms`) or has any report of it in these months. A report counts as in once a run of it is
    confirmed; one that is only uploaded is named as not added, unless it has no rows (a month with no cash back), when
    there is nothing in it to add (#942). "None this month" settles a platform's month. Amazon's B2B report isn't asked for
    when Amazon's own workbook shows no sale to a registered buyer that month (#943)."""
    if not months:
        return []
    bound = "nullif(current_setting('app.tenant_id', true), '')::uuid"
    wanted = sorted({f"{m:%Y-%m}" for m in months})
    confirmed: set[tuple[str, str, str]] = set()
    uploaded: set[tuple[str, str, str]] = set()
    for r in tx.execute(text("select marketplace, report_type, status, summary -> 'months' as months,"
                             " coalesce((summary ->> 'total')::int = 0, false) as no_rows from imports.import_runs"
                             f" where business_id = {bound} and status <> 'discarded' and upload_id is not null")):
        for m in r.months or []:
            if m in wanted and r.marketplace in coverage.PLATFORM_SECTIONS:
                (confirmed if r.status == "confirmed" or r.no_rows else uploaded).add((r.marketplace, m, r.report_type))
    none = {(r.section, f"{r.month:%Y-%m}") for r in tx.execute(
        text(f"select section, month from imports.period_confirmations where business_id = {bound}"))}
    no_b2b = {("amazon", m, "mtr_b2b") for m in summaries.months_without_b2b(tx, wanted)}
    out = []
    for platform in coverage.PLATFORM_SECTIONS:
        for m in wanted:
            seen = {t for p, month, t in confirmed | uploaded if (p, month) == (platform, m)}
            if (platform, m) in none or (platform not in platforms and not seen):
                continue
            if not seen:
                out.append(ReportGap(platform, m, (), False))
                continue
            waiting = tuple(sorted(t for t in seen if (platform, m, t) not in confirmed))
            missing = tuple(t for t in coverage.required_reports(platform)
                            if t not in seen and (platform, m, t) not in no_b2b)
            out += [ReportGap(platform, m, missing, False)] if missing else []
            out += [ReportGap(platform, m, waiting, True)] if waiting else []
    return out
