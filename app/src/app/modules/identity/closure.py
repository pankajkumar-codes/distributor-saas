"""identity's records for closing a business (issue #699, docs/ACCOUNT_CLOSURE.md, D-157).

The rows live with the business row they change. Every read and write runs in the owner's tenant unit of work under
row-level security; the status of the business changes only through `identity.auth_set_closing`, which checks that
the caller is an active owner. The orchestration (download check, survey, offer, mails) is app.account's.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import text

from platform_common.errors import Conflict
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork


@dataclass(frozen=True)
class ClosureRequest:
    id: uuid.UUID
    requested_at: datetime
    erase_after: datetime
    reasons: list[str]
    call_me: bool


def open_request(uow: UnitOfWork) -> ClosureRequest | None:
    r = uow.tx.execute(text(
        "select id, requested_at, erase_after, reasons, call_me from identity.closure_requests"
        " where business_id = :b and undone_at is null and erased_at is null"
    ), {"b": uow.principal.business_id}).one_or_none()
    return None if r is None else ClosureRequest(r.id, r.requested_at, r.erase_after, list(r.reasons), r.call_me)


def lock(uow: UnitOfWork) -> None:
    """Serialises closing, undoing and taking the offer for one business until the transaction ends."""
    uow.tx.execute(text("select pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                   {"k": f"closure:{uow.principal.business_id}"})


def offers_since(uow: UnitOfWork, since: datetime) -> int:
    """Retention credits this business was given at or after `since`."""
    return uow.tx.execute(text(
        "select count(*) from identity.retention_credits where business_id = :b and granted_at >= :s"
    ), {"b": uow.principal.business_id, "s": since}).scalar_one()


def grant_offer(uow: UnitOfWork, months: int) -> uuid.UUID:
    cid = uuid7()
    uow.tx.execute(text(
        "insert into identity.retention_credits (id, business_id, kind, months, reason, granted_by)"
        " values (:i, :b, 'free_filing_month', :m, 'closure_offer', :u)"
    ), {"i": cid, "b": uow.principal.business_id, "m": months, "u": uow.principal.user_id})
    return cid


def start(uow: UnitOfWork, now: datetime, window_days: int, reasons: list[str], comment: str | None,
          call_me: bool, phone: str | None) -> ClosureRequest:
    """Writes the request and turns the business to `closing`, in the caller's transaction."""
    b = uow.principal.business_id
    # Serialise two closes of one business; the partial unique index is the backstop.
    lock(uow)
    if open_request(uow) is not None:
        raise Conflict("already_closing", "this business is already closing")
    rid, erase_after = uuid7(), now + timedelta(days=window_days)
    uow.tx.execute(text(
        "insert into identity.closure_requests (id, business_id, requested_by, requested_at, erase_after, reasons,"
        " comment, call_me, phone) values (:i, :b, :u, :at, :e, :r, :c, :m, :p)"
    ), {"i": rid, "b": b, "u": uow.principal.user_id, "at": now, "e": erase_after, "r": reasons, "c": comment,
        "m": call_me, "p": phone})
    if not uow.tx.execute(text("select identity.auth_set_closing(:b, true)"), {"b": b}).scalar_one():
        raise Conflict("already_closing", "this business is already closing")
    return ClosureRequest(rid, now, erase_after, reasons, call_me)


def undo(uow: UnitOfWork, now: datetime) -> ClosureRequest:
    b = uow.principal.business_id
    lock(uow)
    req = open_request(uow)
    if req is None:
        raise Conflict("not_closing", "this business is not closing")
    uow.tx.execute(text(
        "update identity.closure_requests set undone_at = :at, undone_by = :u where id = :i"
    ), {"at": now, "u": uow.principal.user_id, "i": req.id})
    uow.tx.execute(text("select identity.auth_set_closing(:b, false)"), {"b": b})
    return req


# Part 3: the daily worker task. ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class DueClosure:
    request_id: uuid.UUID
    business_id: uuid.UUID
    owner_id: uuid.UUID
    erase_after: datetime
    reminded: bool


def due(tx, remind_days: int) -> list[DueClosure]:
    """Open closures whose erase date is `remind_days` days away or has passed, across businesses, as IDs and times
    only (identity.auth_closures_due, the task's one read across businesses). Everything else runs per business."""
    rows = tx.execute(text(
        "select request_id, business_id, owner_id, erase_after, reminded from identity.auth_closures_due(:d)"
    ), {"d": timedelta(days=remind_days)})
    return [DueClosure(r.request_id, r.business_id, r.owner_id, r.erase_after, r.reminded) for r in rows]


def mark_reminded(uow: UnitOfWork, request_id: uuid.UUID, now: datetime) -> bool:
    """Claims the reminder for this request in the business's own unit of work; False if it was already sent."""
    return uow.tx.execute(text(
        "update identity.closure_requests set reminded_at = :at"
        " where id = :i and reminded_at is null and undone_at is null and erased_at is null"
    ), {"at": now, "i": request_id}).rowcount == 1


def erase(tx, business_id: uuid.UUID) -> dict[str, int]:
    """Deletes every row of a business whose closing is due (identity.erase_closed_business), in the caller's
    transaction; rows deleted per table. The function itself refuses a business that is not due."""
    return tx.execute(text("select identity.erase_closed_business(:b)"), {"b": business_id}).scalar_one()
