"""Support requests raised inside Kartaa (issue #812, docs/SUPPORT_REQUESTS.md).

Customer side, under the business's own transaction (row-level security keeps it to the bound business; a support
grant's read-only view sees none):

    create      a request with its first message; mails support@ after commit
    list_mine   owners and admins see every request of the business, other roles their own
    get         one request with its messages (the same visibility)
    reply       adds a customer message; a request that was answered or closed is open again; mails support@
    close       the customer says it is solved
    reopen      a solved request is open again (issue #844); writing a message does that too

Staff side (the internal team area builds the screens): every call goes through a definer function guarded by
identity.auth_support_caller(), and `require_staff` refuses anyone else first with the 404 of an unknown route.

The category list lives in the web app (web/src/screens/help/supportCategories.ts), so it can change without a
migration; the server keeps the code and the label the customer saw.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.business import interface as business
from platform_common import audit
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.ids import uuid7
from platform_common.mail_templates import SUPPORT_EMAIL, origin
from platform_common.mailer import send_after_commit
from platform_common.uow import UnitOfWork

from .providers import mailer

SUBJECT_MAX = 150
BODY_MAX = 4000
# Enough for a real problem, few enough that a stuck script can't fill the inbox.
REQUESTS_PER_DAY = 10
MESSAGES_PER_DAY = 50
SEE_ALL_ROLES = frozenset({"owner", "admin"})
STATUSES = ("open", "answered", "closed")
DELETED_LOGIN_DOMAIN = "@deleted.invalid"
CATEGORY_CODE = re.compile(r"[a-z][a-z_]{1,39}", re.ASCII)


@dataclass(frozen=True)
class Message:
    id: uuid.UUID
    author: str  # customer | staff
    body: str
    created_at: datetime
    mine: bool  # written by the signed-in person (always False for staff messages)


@dataclass(frozen=True)
class Request:
    id: uuid.UUID
    category: str
    category_label: str
    subject: str
    status: str
    created_at: datetime
    last_message_at: datetime
    last_author: str
    closed_at: datetime | None
    mine: bool


def _text(value: str, field: str, limit: int) -> str:
    v = (value or "").strip()
    if not v:
        raise Invalid(f"{field}_required", f"write a {field}", field=field)
    if len(v) > limit:
        raise Invalid(f"{field}_too_long", f"at most {limit} characters", field=field)
    return v


def _one_line(value: str) -> str:
    return " ".join(value.split())


def _sees_all(uow: UnitOfWork) -> bool:
    return uow.principal.role in SEE_ALL_ROLES


_COLS = ("id, category, category_label, subject, status, created_at, last_message_at, last_author, closed_at,"
         " created_by = :me as mine")


def _row(r) -> Request:
    return Request(**r._mapping)


def create(uow: UnitOfWork, *, category: str, category_label: str, subject: str, body: str) -> tuple[Request, list[Message]]:
    me = uow.principal.user_id
    category = (category or "").strip()
    if not CATEGORY_CODE.fullmatch(category):  # the database's own check, so a bad code is a 422, never a 500
        raise Invalid("category_invalid", "choose what the problem is about", field="category")
    label = _text(category_label, "category_label", 80)
    subject = _text(subject, "subject", SUBJECT_MAX)
    body = _text(body, "message", BODY_MAX)
    recent = uow.tx.execute(
        text("select count(*) from identity.support_requests"
             " where created_by = :me and created_at > now() - interval '1 day'"), {"me": me}).scalar_one()
    if recent >= REQUESTS_PER_DAY:
        raise Conflict("too_many_requests", "you have sent many requests today; add to an open one instead")
    rid = uuid7()
    b = uow.principal.business_id
    name = business.display_name(uow.tx)  # kept on the request: staff can't read it across businesses
    uow.tx.execute(
        text("insert into identity.support_requests"
             " (id, business_id, business_name, created_by, category, category_label, subject)"
             " values (:id, :b, :n, :me, :c, :l, :s)"),
        {"id": rid, "b": b, "n": name or None, "me": me, "c": category, "l": label, "s": subject})
    _insert_message(uow.tx, rid, b, me, body)
    send_after_commit(uow, mailer(), "support_request_new_support", SUPPORT_EMAIL, {
        "business_name": _one_line(name or "A business"),
        "requester_email": _own_email(uow.tx) or "unknown",
        "category": _one_line(label), "subject": _one_line(subject), "message": _one_line(body),
        "request_id": str(rid)})
    return get(uow, rid)


def _insert_message(tx: Session, rid: uuid.UUID, b: uuid.UUID, me: uuid.UUID, body: str) -> None:
    sent = tx.execute(
        text("select count(*) from identity.support_request_messages"
             " where author_user_id = :me and author = 'customer' and created_at > now() - interval '1 day'"),
        {"me": me}).scalar_one()
    if sent >= MESSAGES_PER_DAY:
        raise Conflict("too_many_messages", "you have sent many messages today; try again tomorrow")
    tx.execute(
        text("insert into identity.support_request_messages (id, request_id, business_id, author, author_user_id, body)"
             " values (:id, :r, :b, 'customer', :me, :body)"),
        {"id": uuid7(), "r": rid, "b": b, "me": me, "body": body})


def _own_email(tx: Session) -> str | None:
    return tx.execute(
        text("select email from identity.users where id = nullif(current_setting('app.user_id', true), '')::uuid")
    ).scalar()


def list_mine(uow: UnitOfWork, status: str | None = None) -> list[Request]:
    if status is not None and status not in STATUSES:
        raise Invalid("status_invalid", "open, answered or closed", field="status")
    rows = uow.tx.execute(
        text(f"select {_COLS} from identity.support_requests"
             " where (:all or created_by = :me) and (cast(:st as text) is null or status = :st)"
             " order by last_message_at desc, id desc limit 200"),
        {"all": _sees_all(uow), "me": uow.principal.user_id, "st": status}).all()
    return [_row(r) for r in rows]


def _find(uow: UnitOfWork, rid: uuid.UUID, *, lock: bool = False) -> Request:
    r = uow.tx.execute(
        text(f"select {_COLS} from identity.support_requests where id = :id and (:all or created_by = :me)"
             + (" for update" if lock else "")),
        {"id": rid, "all": _sees_all(uow), "me": uow.principal.user_id}).first()
    if r is None:
        raise Deny("not_found")
    return _row(r)


def get(uow: UnitOfWork, rid: uuid.UUID) -> tuple[Request, list[Message]]:
    req = _find(uow, rid)
    rows = uow.tx.execute(
        text("select id, author, body, created_at, (author = 'customer' and author_user_id = :me) as mine"
             " from identity.support_request_messages where request_id = :r order by created_at, id"),
        {"r": rid, "me": uow.principal.user_id}).all()
    return req, [Message(**r._mapping) for r in rows]


def reply(uow: UnitOfWork, rid: uuid.UUID, body: str) -> tuple[Request, list[Message]]:
    body = _text(body, "message", BODY_MAX)
    req = _find(uow, rid, lock=True)
    _insert_message(uow.tx, rid, uow.principal.business_id, uow.principal.user_id, body)
    uow.tx.execute(
        text("update identity.support_requests set status = 'open', closed_at = null, last_message_at = now(),"
             " last_author = 'customer' where id = :id"), {"id": rid})
    send_after_commit(uow, mailer(), "support_request_reply_support", SUPPORT_EMAIL, {
        "business_name": _one_line(business.display_name(uow.tx) or "A business"),
        "requester_email": _own_email(uow.tx) or "unknown",
        "subject": _one_line(req.subject), "message": _one_line(body), "request_id": str(rid)})
    return get(uow, rid)


def close(uow: UnitOfWork, rid: uuid.UUID) -> tuple[Request, list[Message]]:
    _find(uow, rid, lock=True)
    uow.tx.execute(
        text("update identity.support_requests set status = 'closed', closed_at = coalesce(closed_at, now())"
             " where id = :id"), {"id": rid})
    return get(uow, rid)


def reopen(uow: UnitOfWork, rid: uuid.UUID) -> tuple[Request, list[Message]]:
    """Open a solved request again (issue #844). It waits for the team again; a request not solved is left as it is."""
    _find(uow, rid, lock=True)
    uow.tx.execute(
        text("update identity.support_requests set status = 'open', closed_at = null where id = :id and status = 'closed'"),
        {"id": rid})
    return get(uow, rid)


# --- Staff ------------------------------------------------------------------------------------------------------------


def require_staff(tx: Session) -> None:
    """The one guard for the staff routes: a support account with two-step sign-in on (identity.auth_support_caller).
    Anyone else gets the 404 of a route that doesn't exist."""
    if tx.execute(text("select identity.auth_support_caller() is not null")).scalar() is not True:
        raise Deny("not_found")


def inbox(tx: Session, status: str | None, before_at: datetime | None, before_id: uuid.UUID | None, limit: int):
    if status is not None and status not in STATUSES:
        raise Invalid("status_invalid", "open, answered or closed", field="status")
    return tx.execute(
        text("select * from identity.support_inbox(:st, :at, :bid, :n)"),
        {"st": status, "at": before_at, "bid": before_id, "n": limit}).all()


def for_staff(tx: Session, rid: uuid.UUID):
    req = tx.execute(text("select * from identity.support_request_for_staff(:id)"), {"id": rid}).first()
    if req is None:
        raise Deny("not_found")
    msgs = tx.execute(text("select * from identity.support_messages_for_staff(:id)"), {"id": rid}).all()
    return req, msgs


def staff_reply(uow: UnitOfWork, rid: uuid.UUID, message_id: uuid.UUID, body: str):
    body = _text(body, "message", BODY_MAX)
    outcome = uow.tx.execute(text("select identity.support_reply_as_staff(:id, :m, :body)"),
                             {"id": rid, "m": message_id, "body": body}).scalar()
    if outcome is None:
        raise Deny("not_found")
    if outcome == "taken":
        raise Conflict("message_id_taken", "this message_id belongs to another request; choose a new one")
    req, msgs = for_staff(uow.tx, rid)
    if outcome == "repeat":  # a retry: the message is already there and its email already went
        return req, msgs
    # On the staff member's own log: the customer sees "Kartaa support", never who.
    audit.record(uow, "staff.request_replied", "support_request", rid, data={"message_id": str(message_id)}, user_level=True)
    # A login that was deleted (auth_delete_my_login) keeps a placeholder address that must never be mailed.
    if req.requester_email and not req.requester_email.endswith(DELETED_LOGIN_DOMAIN):
        send_after_commit(uow, mailer(), "support_request_answered", req.requester_email, {
            "subject": _one_line(req.subject), "business_name": _one_line(req.business_name),
            "link": f"{origin()}/b/{req.business_id}/help/requests/{rid}"})
    return req, msgs


def staff_set_status(uow: UnitOfWork, rid: uuid.UUID, status: str):
    if status not in STATUSES:
        raise Invalid("status_invalid", "open, answered or closed", field="status")
    was = for_staff(uow.tx, rid)[0].status
    if was != status:
        if not uow.tx.execute(text("select identity.support_set_status_as_staff(:id, :st)"), {"id": rid, "st": status}).scalar():
            raise Deny("not_found")
        audit.record(uow, "staff.request_status_changed", "support_request", rid, data={"from": was, "to": status},
                     user_level=True)
    return for_staff(uow.tx, rid)
