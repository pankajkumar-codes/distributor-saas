"""/api/v1/staff/* (D-187): the company's own area. Customer numbers, customer email lists, and the team itself.

Every route but /staff/me takes a unit of work from staff.py, which refuses anyone whose role doesn't cover it. The
database functions check the same rule again, so a route that forgot it would still read nothing.
"""

import uuid
from collections import Counter
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from platform_common import audit
from platform_common.authprovider import AuthProvider
from platform_common.errors import Conflict, Deny
from platform_common.ids import uuid7
from platform_common.mailer import Mailer, send_after_commit
from platform_common.uow import MeUoW, parse_id

from .api_auth import _email, error_responses
from .providers import auth_provider, mailer
from .sites import team_origin
from .staff import AREAS, StaffEmailsUoW, StaffNumbersUoW, StaffTeamUoW, may

router = APIRouter(prefix="/staff", tags=["staff"])

Role = Literal["owner", "support", "marketing", "product"]
Kind = Literal["invoices", "gst", "both", "not_set_up", "no_business"]
KINDS: tuple[Kind, ...] = ("invoices", "gst", "both", "not_set_up", "no_business")
INVITE_DAYS = 7
MONTHS_SHOWN = 12


class StaffMe(BaseModel):
    email: str
    role: Role
    two_step_on: bool
    areas: list[Literal["support", "numbers", "emails", "team"]]  # empty until two-step sign-in is on


@router.get("/me", response_model=StaffMe, responses=error_responses(404))
def staff_me(uow: MeUoW):
    """The signed-in company account, also before two-step sign-in is on, so its pages can ask for that first."""
    me = uow.tx.execute(
        text("select email, staff_role, totp_enabled_at is not null as two_step from identity.users where id = :me"),
        {"me": uow.principal.user_id},
    ).one()
    if me.staff_role is None:
        raise Deny("not_found")
    return StaffMe(email=me.email, role=me.staff_role, two_step_on=me.two_step, areas=[a for a in AREAS if may(uow, a)])


# --- Customers --------------------------------------------------------------------


class KindCount(BaseModel):
    kind: Kind
    businesses: int  # 0 for no_business
    people: int  # one person can own several businesses, so can count in more than one kind


class MonthCount(BaseModel):
    month: str  # 2026-12, in India
    businesses: int


class Customers(BaseModel):
    people: int  # everyone who signed up and still has a login
    owners: int  # of them, the ones with an open business
    businesses: int
    kinds: list[KindCount]
    new_businesses: list[MonthCount]  # the last 12 months that had any, newest first
    can_see_emails: bool


@router.get("/customers", response_model=Customers, responses=error_responses(404))
def customers(uow: StaffNumbersUoW):
    rows = uow.tx.execute(
        text(
            "select user_id, business_id, kind, to_char(joined_at at time zone 'Asia/Kolkata', 'YYYY-MM') as month"
            " from identity.auth_staff_customers()"
        )
    ).all()
    owned = [r for r in rows if r.business_id is not None]
    months = Counter(m for _, m in {(r.business_id, r.month) for r in owned})
    people = uow.tx.execute(text("select identity.auth_staff_people()")).scalar()
    return Customers(
        people=people,
        owners=len({r.user_id for r in owned}),
        businesses=len({r.business_id for r in owned}),
        kinds=[
            KindCount(
                kind=k,
                businesses=len({r.business_id for r in owned if r.kind == k}),
                people=len({r.user_id for r in rows if r.kind == k}),
            )
            for k in KINDS
        ],
        new_businesses=[MonthCount(month=m, businesses=months[m]) for m in sorted(months, reverse=True)[:MONTHS_SHOWN]],
        can_see_emails=may(uow, "emails"),
    )


class UsageCount(BaseModel):
    bucket: str
    people: int


class UsageMonth(BaseModel):
    month: str  # 2026-12
    people: int  # different people who opened Kartaa that month
    channels: list[UsageCount]  # computer_browser, phone_browser, installed, android_app; one person can be in several
    devices: list[UsageCount]  # android, ios, windows, mac, other; one person can be in several
    ways: list[UsageCount]  # '1': used one way that month, '2+': more than one


class Usage(BaseModel):
    months: list[UsageMonth]  # the last 12 months that had any, newest first


@router.get("/usage", response_model=Usage, responses=error_responses(404))
def usage(uow: StaffNumbersUoW):
    """How customers opened Kartaa (#825, D-184): counts per month by way and kind of device, never who."""
    rows = uow.tx.execute(
        text("select month, dimension, bucket, people from identity.auth_usage_counts(:n)"), {"n": MONTHS_SHOWN}
    ).all()
    months: dict[str, UsageMonth] = {}
    for r in rows:
        key = r.month.strftime("%Y-%m")
        m = months.setdefault(key, UsageMonth(month=key, people=0, channels=[], devices=[], ways=[]))
        if r.dimension == "all":
            m.people = int(r.people)
        else:
            {"channel": m.channels, "os": m.devices, "ways": m.ways}[r.dimension].append(
                UsageCount(bucket=r.bucket, people=int(r.people))
            )
    return Usage(months=[months[k] for k in sorted(months, reverse=True)])


class CustomerEmails(BaseModel):
    kind: Kind | None
    emails: list[str]


@router.get("/customers/emails", response_model=CustomerEmails, responses=error_responses(404, 422))
def customer_emails(uow: StaffEmailsUoW, response: Response, kind: Annotated[Kind | None, Query()] = None):
    """The owners' addresses, all or one kind, each once. Opening a list is recorded on the caller's own audit log."""
    emails = uow.tx.execute(
        text(
            "select distinct email from identity.auth_staff_customers()"
            " where email is not null and (cast(:k as text) is null or kind = :k) order by email"
        ),
        {"k": kind},
    ).scalars().all()
    audit.record(uow, "staff.emails_viewed", "user", uow.principal.user_id,
                 data={"kind": kind or "all", "count": len(emails)}, user_level=True)
    response.headers["Cache-Control"] = "no-store"
    return CustomerEmails(kind=kind, emails=list(emails))


# --- Team -------------------------------------------------------------------------


class TeamMember(BaseModel):
    id: uuid.UUID
    joined: bool  # false: invited, account not set up yet
    email: str
    role: Role
    two_step_on: bool
    since: datetime
    invite_expires_at: datetime | None
    invite_expired: bool
    me: bool


class Team(BaseModel):
    people: list[TeamMember]


@router.get("/team", response_model=Team, responses=error_responses(404))
def team(uow: StaffTeamUoW):
    rows = uow.tx.execute(
        text(
            "select id, joined, email, role, two_step, since, expires_at, me, coalesce(expires_at <= now(), false) as expired"
            " from identity.auth_staff_team() order by joined desc, since, id"
        )
    ).all()
    return Team(
        people=[
            TeamMember(id=r.id, joined=r.joined, email=r.email, role=r.role, two_step_on=r.two_step, since=r.since,
                       invite_expires_at=r.expires_at, invite_expired=r.expired, me=r.me)
            for r in rows
        ]
    )


class StaffInviteIn(BaseModel):
    email: str = Field(max_length=254)
    role: Role


class StaffInviteOut(BaseModel):
    id: uuid.UUID
    email: str
    role: Role
    expires_at: datetime


ROLE_LABELS = {"owner": "Owner", "support": "Support", "marketing": "Marketing", "product": "Product"}
_REFUSED = {
    "IDS03": ("already_customer", "This email is already enrolled as a customer. Enter a different email for this person."),
    "IDS04": ("already_on_team", "This email is already on the team."),
}


@router.post("/team/invites", status_code=201, response_model=StaffInviteOut, responses=error_responses(404, 409, 422))
def invite(body: StaffInviteIn, uow: StaffTeamUoW, mail: Annotated[Mailer, Depends(mailer)]):
    """Adds a hire. Only this email can then set up an account on the team address. Adding it again replaces the
    earlier invitation and sends the email again."""
    email, invite_id = _email(body.email), uuid7()
    try:
        with uow.tx.begin_nested():
            expires_at = uow.tx.execute(
                text("select identity.auth_staff_invite(:i, :e, :r, :d)"),
                {"i": invite_id, "e": email, "r": body.role, "d": INVITE_DAYS},
            ).scalar_one()
    except DBAPIError as e:
        refused = _REFUSED.get(getattr(e.orig, "sqlstate", None) or "")
        if refused is None:
            raise
        code, words = refused
        raise Conflict(code, words, field="email", fix=words) from None  # `fix` is what the page shows
    audit.record(uow, "staff.invited", "staff_invite", invite_id, data={"role": body.role}, user_level=True)
    send_after_commit(uow, mail, "staff_invite", email,
                      {"role_label": ROLE_LABELS[body.role], "days": str(INVITE_DAYS), "link": f"{team_origin()}/setup"})
    return StaffInviteOut(id=invite_id, email=email, role=body.role, expires_at=expires_at)


@router.delete("/team/invites/{invite_id}", status_code=204, responses=error_responses(404))
def cancel_invite(invite_id: str, uow: StaffTeamUoW):
    iid = parse_id(invite_id)
    if not uow.tx.execute(text("select identity.auth_staff_cancel_invite(:i)"), {"i": iid}).scalar():
        raise Deny("not_found")
    audit.record(uow, "staff.invite_cancelled", "staff_invite", iid, user_level=True)
    return Response(status_code=204)


class RoleIn(BaseModel):
    role: Role


@router.patch("/team/people/{user_id}", status_code=204, responses=error_responses(404, 422))
def change_role(user_id: str, body: RoleIn, uow: StaffTeamUoW):
    """Takes effect on the person's next request. Not on yourself, so an owner always remains."""
    uid = parse_id(user_id)
    was = uow.tx.execute(text("select identity.auth_staff_set_role(:u, :r)"), {"u": uid, "r": body.role}).scalar()
    if was is None:
        raise Deny("not_found")
    if was != body.role:
        audit.record(uow, "staff.role_changed", "user", uid, data={"from": was, "to": body.role}, user_level=True)
    return Response(status_code=204)


@router.delete("/team/people/{user_id}", status_code=204, responses=error_responses(404))
def remove(user_id: str, uow: StaffTeamUoW, idp: Annotated[AuthProvider, Depends(auth_provider)]):
    """Ends the person's access now: their sessions end and their login is deleted. Not yourself."""
    uid = parse_id(user_id)
    old_sub = uow.tx.execute(text("select identity.auth_staff_remove(:u)"), {"u": uid}).scalar()
    if old_sub is None:
        raise Deny("not_found")
    audit.record(uow, "staff.removed", "user", uid, user_level=True)
    idp.delete_user(old_sub)  # inside the transaction, as delete_login: if the provider refuses, nothing is kept
    return Response(status_code=204)
