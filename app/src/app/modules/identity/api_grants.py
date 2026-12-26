"""Support grants, the owner's side (LLD-2 §6.1, NF-1, TD-16).

An owner gives the support team read-only access to the sections of the business they pick
(platform_common.support_access, D-195) for a fixed time (refdata support.grant_hours,
24 h in R1), may change the sections meanwhile, and may end it early. One grant is active at a
time: a new one ends the one before. Owners and admins see the list, with how many pages
support viewed under each grant (the support.view audit rows).

Every route runs in `business_uow`. sg_tenant lets only an owner write a grant and
sg_tenant_read lets owners and admins read them, so the database holds the role rule as
well as `require()`; every query also filters by the bound business. A grant from
another business, or an unknown one, is the same 404 as an unknown business.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.modules.business.interface import display_name
from app.modules.refdata import value_on
from platform_common import audit
from platform_common.errors import Conflict, Deny
from platform_common.ids import uuid7
from platform_common.mail_templates import SUPPORT_EMAIL
from platform_common.mailer import Mailer, send_after_commit
from platform_common.permissions import Permission, require
from platform_common.support_access import SECTIONS
from platform_common.uow import BusinessUoW, UnitOfWork, parse_id

from .providers import mailer
from .service import audit_log

router = APIRouter(tags=["support"])
IST = timezone(timedelta(hours=5, minutes=30))
GRANT = [Depends(require(Permission.SUPPORT_GRANT))]
VIEW = [Depends(require(Permission.AUDIT_VIEW))]
PAGE = 50  # grants shown; at most one a day in practice


Section = Literal["customers", "products", "invoices", "purchases", "uploads", "returns", "settings"]
assert set(Section.__args__) == set(SECTIONS)
# At least one: access to nothing is no access, and the owner always chooses.
Sections = Annotated[list[Section], Field(min_length=1, max_length=len(SECTIONS))]


class GrantIn(BaseModel):
    sections: Sections
    reason: str | None = Field(None, max_length=500)


class SectionsIn(BaseModel):
    sections: Sections


class Person(BaseModel):
    user_id: uuid.UUID
    name: str


class GrantOut(BaseModel):
    id: uuid.UUID
    given_at: datetime
    expires_at: datetime
    given_by: Person
    reason: str | None
    sections: list[Section]  # empty on access given before sections could be chosen: it opens nothing
    status: str  # active | expired | revoked
    ended_at: datetime | None  # when it expired or was revoked; null while active
    ended_by: Person | None  # who revoked it (also the owner whose new grant replaced it)
    pages_viewed: int


class GrantsOut(BaseModel):
    grants: list[GrantOut]


def _business(uow: UnitOfWork) -> uuid.UUID:
    return uow.principal.business_id


_SELECT = """
select g.id, g.starts_at, g.expires_at, g.revoked_at, g.reason, g.granted_by, g.revoked_by,
       coalesce(gp.name, gp.email) as given_by_name, coalesce(rp.name, rp.email) as revoked_by_name,
       g.sections, now() as now
from identity.support_grants g
left join identity.member_profiles(array(
    select user_id from identity.memberships where business_id = :b)) gp on gp.user_id = g.granted_by
left join identity.member_profiles(array(
    select user_id from identity.memberships where business_id = :b)) rp on rp.user_id = g.revoked_by
where g.business_id = :b
"""


def _in_order(sections) -> list[str]:
    return [s for s in SECTIONS if s in set(sections)]


def section_names(sections) -> str:
    return ", ".join(SECTIONS[s] for s in _in_order(sections))


def _out(r, pages_viewed: int) -> GrantOut:
    if r.revoked_at is not None:
        status, ended_at = "revoked", r.revoked_at
    elif r.expires_at <= r.now:
        status, ended_at = "expired", r.expires_at
    else:
        status, ended_at = "active", None
    return GrantOut(
        id=r.id,
        given_at=r.starts_at,
        expires_at=r.expires_at,
        given_by=Person(user_id=r.granted_by, name=r.given_by_name or "Former member"),
        reason=r.reason,
        sections=_in_order(r.sections),
        status=status,
        ended_at=ended_at,
        ended_by=None
        if r.revoked_by is None
        else Person(user_id=r.revoked_by, name=r.revoked_by_name or "Former member"),
        pages_viewed=pages_viewed,
    )


def _one(uow: UnitOfWork, grant_id: uuid.UUID) -> GrantOut:
    row = uow.tx.execute(text(_SELECT + " and g.id = :g"), {"b": _business(uow), "g": grant_id}).one_or_none()
    if row is None:
        raise Deny("not_found")
    return _out(row, audit_log.pages_viewed(uow, [grant_id]).get(grant_id, 0))


def _end_active(uow: UnitOfWork) -> uuid.UUID | None:
    """Ends the business's active grant, if any, as revoked by the caller. Returns its ID."""
    return uow.tx.execute(
        text(
            "update identity.support_grants set revoked_at = now(), revoked_by = :me"
            " where business_id = :b and revoked_at is null and now() < expires_at returning id"
        ),
        {"b": _business(uow), "me": uow.principal.user_id},
    ).scalar()


@router.post("/b/{business_id}/support-grants", status_code=201, response_model=GrantOut, dependencies=GRANT)
def give_grant(body: GrantIn, uow: BusinessUoW, mail: Annotated[Mailer, Depends(mailer)]):
    """Gives support read-only access to the chosen sections for support.grant_hours from now, ending the active
    grant if there is one, and tells the support address, so the hours aren't lost unseen."""
    bid = _business(uow)
    reason = (body.reason or "").strip() or None
    sections = _in_order(body.sections)
    # The length in force on the database's date in India: the grant's start and expiry
    # are the database's now(), so the refdata date comes from the same clock.
    today = uow.tx.execute(text("select (now() at time zone 'Asia/Kolkata')::date")).scalar_one()
    hours = value_on(uow.tx, "support.grant_hours", today)
    # One active grant at a time even when two owners click at once: the second waits
    # here, then ends the grant the first just made.
    uow.tx.execute(text("select pg_advisory_xact_lock(hashtextextended('support_grant:' || :b, 0))"), {"b": str(bid)})
    replaced = _end_active(uow)
    if replaced is not None:  # the old grant's own end, as an owner's revoke would record it
        audit.record(uow, "support.revoke", "support_grant", replaced, reason="replaced")
    grant_id = uuid7()
    name = display_name(uow.tx)
    expires_at = uow.tx.execute(
        text(
            "insert into identity.support_grants (id, business_id, granted_by, expires_at, reason, business_name, sections)"
            " values (:id, :b, :me, now() + make_interval(hours => :h), :reason, :name, cast(:sections as text[])) returning expires_at"
        ),
        # The name as the owner sees it, kept for support's list (which can't read other businesses' profiles).
        {"id": grant_id, "b": bid, "me": uow.principal.user_id, "h": hours, "reason": reason,
         "name": name, "sections": sections},
    ).scalar_one()
    data = {"expires_at": expires_at.isoformat(), "sections": sections}
    if replaced is not None:
        data["replaced"] = str(replaced)
    audit.record(uow, "support.grant", "support_grant", grant_id, reason=reason, data=data)
    given = _one(uow, grant_id)
    send_after_commit(uow, mail, "support_access_given", SUPPORT_EMAIL, {
        "business_name": name or "",
        "given_by": given.given_by.name,
        "until": expires_at.astimezone(IST).strftime("%d-%m-%Y, %H:%M"),
        "reason": reason or "",
        "sections": section_names(sections),
    })
    return given


def _active_for_update(uow: UnitOfWork, grant_id: str):
    """The grant's row, locked, or 404; 409 grant_ended when it is no longer active."""
    gid = parse_id(grant_id)
    found = uow.tx.execute(
        text(
            "select id, sections, revoked_at is null and now() < expires_at as active from identity.support_grants"
            " where id = :g and business_id = :b for update"
        ),
        {"g": gid, "b": _business(uow)},
    ).one_or_none()
    if found is None:
        raise Deny("not_found")
    if not found.active:
        raise Conflict("grant_ended", "This support access has already ended.")
    return found


@router.put("/b/{business_id}/support-grants/{grant_id}/sections", response_model=GrantOut, dependencies=GRANT)
def change_sections(grant_id: str, body: SectionsIn, uow: BusinessUoW):
    """Changes what support can see while the access is on; its end time stays. Support's next request follows it."""
    found = _active_for_update(uow, grant_id)
    now, before = _in_order(body.sections), _in_order(found.sections)
    if now != before:
        uow.tx.execute(
            text("update identity.support_grants set sections = cast(:s as text[]) where id = :g and business_id = :b"),
            {"s": now, "g": found.id, "b": _business(uow)},
        )
        audit.record(uow, "support.sections_change", "support_grant", found.id,
                     data={"sections": now, "previous_sections": before})
    return _one(uow, found.id)


@router.post("/b/{business_id}/support-grants/{grant_id}/revoke", response_model=GrantOut, dependencies=GRANT)
def revoke_grant(grant_id: str, uow: BusinessUoW):
    """Ends a grant now. Support's next request is refused: the resolver checks the
    grant on every request. A grant that already ended is 409 grant_ended."""
    gid = _active_for_update(uow, grant_id).id
    uow.tx.execute(
        text(
            "update identity.support_grants set revoked_at = now(), revoked_by = :me where id = :g and business_id = :b"
        ),
        {"g": gid, "b": _business(uow), "me": uow.principal.user_id},
    )
    audit.record(uow, "support.revoke", "support_grant", gid)
    return _one(uow, gid)


@router.get("/b/{business_id}/support-grants", response_model=GrantsOut, dependencies=VIEW)
def list_grants(uow: BusinessUoW):
    """Newest first: the active grant (if any) and past ones, with pages viewed."""
    rows = uow.tx.execute(
        text(_SELECT + " order by g.starts_at desc, g.id desc limit :n"), {"b": _business(uow), "n": PAGE}
    ).all()
    viewed = audit_log.pages_viewed(uow, [r.id for r in rows])
    return GrantsOut(grants=[_out(r, viewed.get(r.id, 0)) for r in rows])
