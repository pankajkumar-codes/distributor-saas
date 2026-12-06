"""GET /api/v1/me/clients: the client view for accountants (docs/CA_WORKSPACE.md, issue #598, D-135).

Every business the caller is an active member of, whose role there may see returns, with its next return due,
how many returns are overdue and one status. Off until refdata `workspace.clients.enabled` is true (a 404).

Tenant isolation: the business IDs come from the caller's own memberships (`list_my_businesses`, read under the
/me context). Each business is then read in its own `member_read_uow`, which checks the session and the active
membership with `identity.auth_resolve` exactly as a /b/{business_id} route does, binds row-level security to that
one business and turns the transaction read only as `app_ro`. A business whose check fails is left out. Nothing
here creates or changes a row: returns that "Your GST filing" has not created yet are worked out from the
frequency and the due-date rules, the same ones `ensure_instances` uses.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.modules.business.interface import add_months, filing_frequency_on, get_profile, quarter_start
from app.modules.filing import periods
from app.modules.identity.interface import list_my_businesses
from app.modules.refdata import value_on
from platform_common.auth import Caller, current_caller
from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny, request_id
from platform_common.permissions import Permission, has_permission
from platform_common.uow import me_read_uow, member_read_uow

router = APIRouter(tags=["workspace"])
log = logging.getLogger("app.workspace")

ENABLED = "workspace.clients.enabled"
MAX = "workspace.clients.max"
QUARTERS = 4  # this quarter and the three before it (spec rule 2)
SOON_DAYS = 7  # "Due this week": due today or within the next 7 days (spec rule 5)
FORM_NAMES = {"GSTR1": "GSTR-1", "GSTR3B": "GSTR-3B", "IFF": "IFF", "PMT06": "PMT-06"}
DONE = ("filed_locked", "skipped")  # rule 4; an IFF marked submitted counts too, an unlocked return does not


class ClientReturnOut(BaseModel):
    instance_id: str | None  # None: "Your GST filing" has not made this return's row yet
    form: Literal["GSTR1", "IFF", "GSTR3B", "PMT06"]
    form_name: str  # 'GSTR-3B'
    period_label: str  # 'Nov 2026' or 'Oct–Dec 2026'
    due_date: date | None  # None: no date exists (quarterly GSTR-3B, state in neither group)


class ClientOut(BaseModel):
    business_id: str
    display_name: str
    gstin: str | None
    role: Literal["owner", "admin", "ca"]
    filing_frequency: Literal["monthly", "quarterly"] | None  # in force today
    # unavailable: this one business could not be worked out (logged); the others still show
    status: Literal["overdue", "due_soon", "on_track", "setup_needed", "unavailable"]
    overdue_count: int
    overdue: list[ClientReturnOut]  # oldest due date first
    next_due: ClientReturnOut | None  # the earliest not-done return due today or later
    days_to_next_due: int | None


class ClientsOut(BaseModel):
    today: date
    clients: list[ClientOut]
    truncated: bool  # more businesses than workspace.clients.max; the first ones by name are shown


@dataclass(frozen=True)
class _Membership:
    business_id: uuid.UUID
    display_name: str
    role: str


def _memberships(caller: Caller, rid: str, today: date) -> tuple[list[_Membership], int] | None:
    """The caller's memberships whose role may see returns, and the cap; None while the switch is off."""
    with me_read_uow(caller, rid) as uow:  # the /me check: a valid session, no business
        if value_on(uow.tx, ENABLED, today) is not True:
            return None
        cap = int(value_on(uow.tx, MAX, today))
        cards = list_my_businesses(uow.tx, uow.principal.user_id)
    mine = [_Membership(c.business_id, c.display_name, c.role) for c in cards if has_permission(c.role, Permission.RETURNS_VIEW)]
    return mine, cap


def _expected(tx, gstin: str, today: date) -> list[tuple[periods.ReturnInstance | None, str, str, date, date, date | None]]:
    """(row or None, form, period label, period start, period end, due date) for every return of the last QUARTERS
    quarters whose period has started, read only: existing rows where "Your GST filing" made them, otherwise
    worked out from the frequency in force at the quarter's start and the due-date refdata (as ensure_instances)."""
    first = add_months(quarter_start(today), -3 * (QUARTERS - 1))
    rows = {(r.form, r.period_start, r.period_end): r for r in periods.instances_between(tx, gstin, first, today)}
    out = []
    for i in range(QUARTERS):
        q = add_months(first, 3 * i)
        if filing_frequency_on(tx, gstin, q) is None:
            continue  # no frequency chosen yet for this quarter: no returns (as list_returns)
        for spec in periods.specs(periods.filer_on(tx, gstin, q), q):
            if spec.start > today:
                continue
            row = rows.get((spec.form, spec.start, spec.end))
            inst = row or periods.ReturnInstance(None, gstin, spec.form, spec.end.strftime("%Y-%m"), spec.start, spec.end, None, "open")
            due = periods.due_now(tx, inst).date
            out.append((row, spec.form, periods.period_label(inst), spec.start, spec.end, due))
    return out


def _client(tx, m: _Membership, role: str, today: date) -> ClientOut:
    profile = get_profile(tx)
    gstin = None if profile is None else profile.gstin
    current = None if gstin is None else filing_frequency_on(tx, gstin, today)
    base = dict(business_id=str(m.business_id), display_name=m.display_name, gstin=gstin, role=role)
    if gstin is None or current is None:
        return ClientOut(**base, filing_frequency=None if current is None else current.frequency, status="setup_needed",
                         overdue_count=0, overdue=[], next_due=None, days_to_next_due=None)  # fmt: skip
    expected = _expected(tx, gstin, today)
    submitted = periods.submitted_on(tx, [r.id for r, *_ in expected if r is not None and r.form == "IFF"])
    pending = []
    for row, form, label, _start, _end, due in expected:
        if row is not None and (row.status in DONE or row.id in submitted):
            continue
        pending.append(ClientReturnOut(instance_id=None if row is None else str(row.id), form=form,
                                       form_name=FORM_NAMES[form], period_label=label, due_date=due))  # fmt: skip
    overdue = sorted((p for p in pending if p.due_date is not None and p.due_date < today), key=lambda p: p.due_date)
    upcoming = sorted((p for p in pending if p.due_date is not None and p.due_date >= today), key=lambda p: p.due_date)
    nxt = upcoming[0] if upcoming else None
    days = None if nxt is None else (nxt.due_date - today).days
    status = "overdue" if overdue else "due_soon" if days is not None and days <= SOON_DAYS else "on_track"
    return ClientOut(**base, filing_frequency=current.frequency, status=status, overdue_count=len(overdue),
                     overdue=overdue, next_due=nxt, days_to_next_due=days)  # fmt: skip


_ORDER = {"overdue": 0, "unavailable": 1, "due_soon": 2, "on_track": 3, "setup_needed": 4}


def _sort_key(c: ClientOut):
    due = c.next_due.due_date if c.next_due and c.next_due.due_date else date.max
    return (_ORDER[c.status], -c.overdue_count, due, c.display_name.casefold(), c.business_id)


def clients_view(caller: Caller, rid: str, today: date) -> ClientsOut:
    found = _memberships(caller, rid, today)
    if found is None:
        raise Deny("not_found")  # the switch is off: the same 404 as an unknown route
    mine, cap = found
    out = []
    for m in mine[:cap]:
        try:
            with member_read_uow(caller, m.business_id, rid) as uow:  # errors of the check itself are never caught here
                role = uow.principal.role  # from this business's own check, not the earlier /me read
                if role not in ("owner", "admin", "ca") or not has_permission(role, Permission.RETURNS_VIEW):
                    continue  # demoted (to Billing) since the list was read: nothing of it
                try:
                    client = _client(uow.tx, m, role, today)
                except Exception:
                    # One business's data (a refdata gap, a frequency conflict) must not blank every client: name it.
                    log.exception("client view: business could not be read",
                                  extra={"request_id": rid, "business_id": str(m.business_id)})  # fmt: skip
                    client = ClientOut(business_id=str(m.business_id), display_name=m.display_name, gstin=None, role=role,
                                       filing_frequency=None, status="unavailable", overdue_count=0, overdue=[],
                                       next_due=None, days_to_next_due=None)  # fmt: skip
            out.append(client)  # only once the business's transaction has closed cleanly
        except Deny as e:
            if e.reason == "session_invalid":
                raise
            continue  # left the business, or it closed, since the list was read: show nothing of it
    return ClientsOut(today=today, clients=sorted(out, key=_sort_key), truncated=len(mine) > cap)


@router.get("/me/clients")
async def my_clients(request: Request, clock: Annotated[Clock, Depends(get_clock)]) -> ClientsOut:
    """Async on purpose, with the work in the threadpool: it opens one unit of work after another itself, and a
    sync route's own threadpool context would be the only one that sees the nesting flag (see platform_common.uow)."""
    caller = current_caller(request)
    return await run_in_threadpool(clients_view, caller, request_id(request), clock.today())
