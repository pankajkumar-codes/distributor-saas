"""The business's audit log as the owner and admin read it (LLD-2 §7): one query for the
screen's pages and the CSV export, so both show the same rows the same way.

Reads platform.v_audit_log under the business's row-level security (rows written under a
support grant are support's, never a member's). Names come from identity.member_profiles,
which needs the caller to be an active member of the business.
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import text

from platform_common import audit
from platform_common.clock import IST
from platform_common.paging import order_by
from platform_common.support_access import ROUTES, SECTIONS
from platform_common.uow import UnitOfWork

from .. import audit_labels


@dataclass(frozen=True)
class Filters:
    kind: str | None
    actor: uuid.UUID | None
    date_from: date  # Indian dates, both ends included
    date_to: date

    def as_data(self) -> dict:
        """For the audit.export row (no email, no amount, no code)."""
        return {"kind": self.kind, "actor": None if self.actor is None else str(self.actor),
                "from": self.date_from.isoformat(), "to": self.date_to.isoformat()}


def ist_midnight(day: date, plus_days: int = 0) -> datetime:
    return datetime.combine(day + timedelta(days=plus_days), time(), IST).astimezone(UTC)


SAME_VISIT = "interval '5 minutes'"

# What each entry says it is. A support session is named by the page it opened (platform_common.support_access). Every
# request it makes is stored, and a page makes several, so `visible` keeps the first of each visit: the same page of the
# same record within five minutes of the last such request is the same visit. A request that only helps a page (which
# switches are on) is shown just when no page was opened near it, so nothing support did can go unseen.
_NAMED = """
with e as (
    select a.*,
           case when a.action <> 'support.view' then null
                when (a.data->>'refused')::boolean then 'refused ' || (a.data->>'route_template')
                else coalesce(r.page, '') end as page,
           case when a.action <> 'support.view' then coalesce(l.label, a.action)
                when (a.data->>'refused')::boolean then 'Tried to open something you did not share'
                when r.page is not null then 'Viewed ' || r.page
                else :plain_view end as what
    from platform.v_audit_log a
    left join unnest(cast(:actions_known as text[]), cast(:labels as text[])) as l(action, label) on l.action = a.action
    left join unnest(cast(:templates as text[]), cast(:pages as text[])) as r(template, page)
           on a.action = 'support.view' and r.template = a.data->>'route_template'
    where a.business_id = :b
), named as (
    select e.*,
           e.at - lag(e.at) over (partition by e.support_grant_id, e.user_id, e.action, e.page, e.target_id
                                  order by e.at, e.id) as since_same,
           coalesce(bool_or(e.page <> '') over (partition by e.support_grant_id, e.action order by e.at
                range between SAME_VISIT preceding and SAME_VISIT following), false) as page_near
    from e
    where RANGE
), visible as (
    select * from named n
    where n.action <> 'support.view'
       or ((n.since_same is null or n.since_same > SAME_VISIT) and (n.page <> '' or not n.page_near))
)
""".replace("SAME_VISIT", SAME_VISIT)

_VIEW_NAMES = {
    "templates": list(ROUTES), "pages": [r.page for r in ROUTES.values()],
    "actions_known": list(audit_labels.ACTIONS), "labels": [label for label, _ in audit_labels.ACTIONS.values()],
    "plain_view": audit_labels.label("support.view"),
}
_ACTOR = ("case when a.support_grant_id is not null then 'Support team' when a.user_id is null then 'System'"
          " else coalesce(p.name, p.email, 'Former member') end")
SORTS = {"when": "q.at", "who": "lower(q.actor_name)", "what": "lower(q.what)"}


def _where(uow: UnitOfWork, f: Filters) -> tuple[str, dict]:
    where = ["true"]
    params: dict = {"b": uow.principal.business_id, "start": ist_midnight(f.date_from), "end": ist_midnight(f.date_to, 1),
                    **_VIEW_NAMES}
    if f.kind is not None:
        where.append("a.action = any(:actions)")
        params["actions"] = audit_labels.actions_of_kind(f.kind)
    if f.actor is not None:
        where.append("a.user_id = :actor and a.support_grant_id is null")
        params["actor"] = f.actor
    return " and ".join(where), params


def rows(uow: UnitOfWork, f: Filters, *, limit: int, offset: int = 0, sort: str | None = None,
         every_request: bool = False) -> list:
    """At most `limit` entries, newest first unless `sort` says otherwise. A visit support made to one page is one entry;
    `every_request` lists each stored request instead (the copy of all the business's data)."""
    where, params = _where(uow, f)
    order = order_by(sort, SORTS, "q.at desc, q.id desc")
    return uow.tx.execute(
        text(
            _NAMED.replace("RANGE", "e.at >= :start and e.at < :end")
            + "select * from (select a.id, a.at, a.user_id, a.support_grant_id, a.action, a.what, a.target_kind, a.target_id,"
            f" a.reason, a.data, {_ACTOR} as actor_name, g.reason as grant_reason"
            f" from {'named' if every_request else 'visible'} a"
            " left join identity.member_profiles(array("
            "     select user_id from identity.memberships where business_id = :b)) p"
            "   on p.user_id = a.user_id and a.support_grant_id is null"
            " left join identity.support_grants g on g.id = a.support_grant_id and g.business_id = :b"
            f" where {where}) q order by {order} limit :limit offset :offset"
        ),
        {**params, "limit": limit, "offset": offset},
    ).all()


def count(uow: UnitOfWork, f: Filters) -> int:
    where, params = _where(uow, f)
    return uow.tx.execute(
        text(_NAMED.replace("RANGE", "e.at >= :start and e.at < :end") + f"select count(*) from visible a where {where}"),
        params,
    ).scalar_one()


def pages_viewed(uow: UnitOfWork, grants: Iterable[uuid.UUID]) -> dict[uuid.UUID, int]:
    """How many pages support opened under each grant, counted as the log shows them. Refused attempts are not views."""
    found = uow.tx.execute(
        text(_NAMED.replace("RANGE", "e.action = 'support.view' and e.support_grant_id = any(:grants)")
             + "select support_grant_id, count(*) as n from visible"
               " where not coalesce((data->>'refused')::boolean, false) group by 1"),
        {"b": uow.principal.business_id, "grants": list(grants), **_VIEW_NAMES},
    )
    return {r.support_grant_id: r.n for r in found}


def actor_of(r) -> tuple[str, str]:
    """(kind, name): support rows are "Support team", rows with no user are "System"."""
    kind = "support" if r.support_grant_id is not None else "system" if r.user_id is None else "member"
    return kind, r.actor_name


def reason_of(r) -> str | None:
    """The entry's own reason; for something support opened, why the owner gave access."""
    if r.action != "support.view":
        return r.reason
    return f"Access was given for: {r.grant_reason}" if r.grant_reason else "No reason was written when access was given"


def details_of(r) -> dict:
    """Only the allowlisted data keys for the row's action (LLD-0 §3.6). A support visit's are the request itself, which
    `what` already says in words. Sections go out by name."""
    if r.action == "support.view":
        return {}
    allowed = audit.ALLOWED_DATA.get(r.action, frozenset())
    found = {k: v for k, v in (r.data or {}).items() if k in allowed}
    return {k: [SECTIONS.get(s, s) for s in v] if k in ("sections", "previous_sections") else v for k, v in found.items()}
