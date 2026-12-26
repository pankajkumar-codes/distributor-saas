"""identity's part of "Download all your data" (issue #699): the team and the business's audit log.

Read under the caller's tenant transaction, so row-level security keeps it to the bound business. The team
list carries the same columns the Team tab shows; no password, code, session or token is exported. The audit
log has every stored row (the screen shows a page support opened once, this lists each request), written as its CSV export writes them (same labels, same
allowlisted details).
"""

from datetime import timedelta

from sqlalchemy import text

from platform_common.clock import IST, get_clock
from platform_common.data_export import Table
from platform_common.uow import UnitOfWork

from .service.audit_log import Filters, actor_of, details_of, reason_of, rows

_TEAM = """
    select p.name, p.email, m.role, m.status, m.created_at, m.deactivated_at, m.deactivation_reason
    from identity.memberships m
    left join identity.member_profiles(array(
        select user_id from identity.memberships where business_id = :b
    )) p on p.user_id = m.user_id
    where m.business_id = :b
    order by m.created_at, m.user_id
"""
_MONTH_MAX = 10_000_000  # no real limit: the list asks for one
_AUDIT_HEADER = ("When (IST)", "Who", "What happened", "Reason or detail")


def _detail(r) -> str:
    reason = reason_of(r)
    parts = [reason] if reason else []
    parts += [f"{k}: {', '.join(v) if k in ('sections', 'previous_sections') else v}"
              for k, v in sorted(details_of(r).items()) if v is not None]
    if r.action == "support.view":  # this copy lists every request support made, not one line per page visit
        parts.append(f"request: {(r.data or {}).get('method')} {(r.data or {}).get('route_template')}")
    return "; ".join(parts)


def export_tables(uow: UnitOfWork) -> list[Table]:
    b = uow.principal.business_id
    created = uow.tx.execute(text("select created_at from identity.businesses where id = :b"), {"b": b}).scalar_one()
    first_day = created.astimezone(IST).date()
    team = uow.tx.execute(text(_TEAM), {"b": b}).all()
    team_table = Table("team", "members",
                       ("name", "email", "role", "status", "joined_at", "deactivated_at", "deactivation_reason"),
                       [tuple(r) for r in team])
    found = []
    last = get_clock().today()
    while last >= first_day:  # newest first, a month at a time, so a long log is never one huge query
        since = max(first_day, last - timedelta(days=30))
        found += rows(uow, Filters(None, None, since, last), limit=_MONTH_MAX, every_request=True)
        last = since - timedelta(days=1)
    audit = Table("team", "audit-log", _AUDIT_HEADER, [
        (f"{r.at.astimezone(IST):%Y-%m-%d %H:%M:%S}", actor_of(r)[1], r.what, _detail(r))
        for r in found
    ])
    support = uow.tx.execute(text(_SUPPORT), {"b": b}).all()  # issue #812
    support_table = Table("support", "requests",
                          ("request_id", "raised_at", "category", "subject", "status", "written_by", "written_at",
                           "message"),
                          [(str(r.id), f"{r.created_at.astimezone(IST):%Y-%m-%d %H:%M:%S}", r.category_label,
                            r.subject, r.status, "Kartaa support" if r.author == "staff" else _member(r.email),
                            f"{r.written_at.astimezone(IST):%Y-%m-%d %H:%M:%S}", r.body) for r in support])
    return [team_table, audit, support_table]


def _member(email: str | None) -> str:
    # a deleted login keeps a placeholder address (auth_delete_my_login), never shown as if it were real
    return "a former member" if not email or email.endswith("@deleted.invalid") else email


# Every request of the business with each message on its own row, oldest first (issue #812).
_SUPPORT = (
    "select q.id, q.created_at, q.category_label, q.subject, q.status, m.author, u.email, m.created_at as written_at,"
    " m.body from identity.support_requests q join identity.support_request_messages m on m.request_id = q.id"
    " left join identity.users u on u.id = m.author_user_id"
    " where q.business_id = :b order by q.created_at, q.id, m.created_at, m.id"
)
