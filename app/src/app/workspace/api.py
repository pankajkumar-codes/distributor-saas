"""GET /api/v1/me/clients: the client view for accountants (docs/CA_WORKSPACE.md, issue #598, D-135).

Every business the caller is an active member of, whose role there may see returns, with its next return due,
how many returns are overdue and one status. Off until refdata `workspace.clients.enabled` is true (a 404).

Tenant isolation: the business IDs come from the caller's own memberships (`list_my_businesses`, read under the
/me context). Each business is then read in its own `member_read_uow`, which checks the session and the active
membership with `identity.auth_resolve` exactly as a /b/{business_id} route does, binds row-level security to that
one business and turns the transaction read only as `app_ro`. A business whose check fails is left out. Nothing
here creates or changes a row: returns that "Your GST filing" has not created yet are worked out by filing's
`client_status` from the frequency and the due-date rules.
"""

import logging
import uuid
from dataclasses import asdict, dataclass
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.modules.filing import interface as filing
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


def _client(tx, m: _Membership, role: str, today: date) -> ClientOut:
    st = filing.client_status(tx, today)
    ret = lambda r: ClientReturnOut(**asdict(r))  # noqa: E731
    return ClientOut(business_id=str(m.business_id), display_name=m.display_name, gstin=st.gstin, role=role,
                     filing_frequency=st.filing_frequency, status=st.status, overdue_count=len(st.overdue),
                     overdue=[ret(r) for r in st.overdue], next_due=None if st.next_due is None else ret(st.next_due),
                     days_to_next_due=st.days_to_next_due)  # fmt: skip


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
