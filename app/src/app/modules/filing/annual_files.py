"""Uploaded files go after the annual return (#706, docs/ANNUAL_RETURN.md section 8, Pankaj's choice).

A file belongs to the financial year it was uploaded in (India date). That is never earlier than the year the file is
about, so no file goes before the annual return of the period it covers. A year's files are deleted only when all of
these hold:

- the business recorded the year's annual return in Kartaa, filed or not required, and the record still stands;
- the business has not asked Kartaa to keep the year's files (`set_keep`);
- today is the planned date or later. The planned date is `annual.uploads.delete.grace_days` days after the latest of:
  the annual return's due date, the day the outcome was recorded, and the day a hold was last lifted;
- every owner was sent the final warning for that planned date at least `annual.uploads.delete.final_warning_days`
  days ago. A warning that went out late moves the deletion later, never the other way.

Each owner gets a first warning when the planned date is set and a final warning the stated days before it. A reopened
return, a hold, or a new planned date stops the old plan: warnings are claimed per planned date, so a new date warns again.

Only the raw file is deleted: what Kartaa read from it, the returns and the figures stay. Files of a year with no
recorded outcome are untouched here; the bucket's own age rule (two years, D-158) is the backstop for those.

`run` is the worker's daily task `annual_file_cleanup`. It does nothing unless both `filing.gstr9.enabled` and
`annual.uploads.delete.enabled` are true. Logs carry IDs and counts only.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.business import interface as business
from app.modules.identity import interface as identity
from app.modules.refdata import RefdataMissing, value_on
from platform_common import audit
from platform_common.clock import IST
from platform_common.errors import Deny
from platform_common.ids import uuid7
from platform_common.mailer import Mailer, send_after_commit
from platform_common.storage import ObjectStore, StoredObject
from platform_common.uow import Principal, UnitOfWork, unit_of_work

from . import annual, periods

log = logging.getLogger("app.filing.annual_files")

SWITCH = "annual.uploads.delete.enabled"
GRACE = "annual.uploads.delete.grace_days"
FINAL = "annual.uploads.delete.final_warning_days"
AREA = "uploads"
TEMPLATE = "annual_files_delete"


def enabled(tx: Session, today: date) -> bool:
    """Both switches. No row on `today` counts as off."""
    try:
        return annual.enabled(tx, today) and value_on(tx, SWITCH, today) is True
    except RefdataMissing:
        return False


def require_enabled(uow: UnitOfWork, today: date) -> None:
    if not enabled(uow.tx, today):
        raise Deny("not_found")


@dataclass(frozen=True)
class FileEvent:
    kind: str
    on_date: date
    delete_on: date | None
    files: int | None
    user_id: uuid.UUID | None


@dataclass(frozen=True)
class Plan:
    fy: str
    files: tuple[StoredObject, ...]  # uploaded in the year and still stored
    keep: bool  # the business asked Kartaa to keep them
    delete_on: date | None  # the planned date; None while no outcome stands or the files are kept
    deleted: int  # how many files Kartaa has deleted for the year so far
    deleted_on: date | None  # the last day it did
    events: tuple[FileEvent, ...]


def _events(tx: Session, gstin: str, fy: str) -> tuple[FileEvent, ...]:
    rows = tx.execute(
        text(f"select kind, on_date, delete_on, files, user_id from filing.annual_file_events where {periods.BOUND}"
             " and gstin = :g and fy = :fy order by at, id"),
        {"g": gstin, "fy": fy},
    ).all()  # fmt: skip
    return tuple(FileEvent(*r) for r in rows)


def files_of(store: ObjectStore, business_id: uuid.UUID, fy: str) -> tuple[StoredObject, ...]:
    """The business's stored uploads whose upload day (India) falls in the year."""
    start, end = annual.year_of(fy)
    return tuple(o for o in store.list_objects(business_id, AREA) if start <= o.modified.astimezone(IST).date() <= end)


def plan(tx: Session, store: ObjectStore, business_id: uuid.UUID, gstin: str, fy: str, today: date) -> Plan:
    events = _events(tx, gstin, fy)
    holds = [e for e in events if e.kind in ("hold_on", "hold_off")]
    keep = bool(holds) and holds[-1].kind == "hold_on"
    gone = [e for e in events if e.kind == "deleted"]
    outcome = annual.state(tx, gstin, fy).outcome
    delete_on = None
    if outcome is not None and not keep:
        base = max(annual.due_date(tx, fy, gstin).date, outcome.at.astimezone(IST).date())
        if holds:
            base = max(base, holds[-1].on_date)
        delete_on = base + timedelta(days=int(value_on(tx, GRACE, today)))
    return Plan(fy, files_of(store, business_id, fy), keep, delete_on, sum(e.files or 0 for e in gone),
                gone[-1].on_date if gone else None, events)  # fmt: skip


def _insert(tx: Session, gstin: str, fy: str, kind: str, today: date, *, delete_on: date | None = None,
            files: int | None = None, user: bool = True) -> uuid.UUID | None:
    """One event row; None when this owner already has this warning for this planned date."""
    who = "nullif(current_setting('app.user_id', true), '')::uuid" if user else "null"
    return tx.execute(
        text("insert into filing.annual_file_events (id, business_id, gstin, fy, kind, on_date, delete_on, files, user_id)"
             " values (:id, nullif(current_setting('app.tenant_id', true), '')::uuid, :g, :fy, :kind, :on, :del, :files,"
             f" {who}) on conflict do nothing returning id"),
        {"id": uuid7(), "g": gstin, "fy": fy, "kind": kind, "on": today, "del": delete_on, "files": files},
    ).scalar()  # fmt: skip


def _lock(tx: Session, gstin: str, fy: str) -> None:
    """The year's files lock, held to the end of the transaction. `set_keep` takes it; the daily task takes it and
    then the annual return's own lock (`annual.lock_year`, which recording and reopening take), always in that order,
    before it reads the plan it deletes by. So a hold or a reopen either lands first and stops the delete, or waits
    until the delete is recorded."""
    tx.execute(text("select pg_advisory_xact_lock(hashtextextended('filing.annual_files:' || :g || ':' || :fy, 0))"),
               {"g": gstin, "fy": fy})  # fmt: skip


def set_keep(uow: UnitOfWork, gstin: str, fy: str, keep: bool, today: date) -> None:
    """Keep the year's uploaded files, or allow deletion again. The same answer again writes nothing. Allowing deletion
    starts the wait and the warnings afresh from today."""
    tx = uow.tx
    _lock(tx, gstin, fy)
    holds = [e for e in _events(tx, gstin, fy) if e.kind in ("hold_on", "hold_off")]
    if (bool(holds) and holds[-1].kind == "hold_on") == keep:
        return
    eid = _insert(tx, gstin, fy, "hold_on" if keep else "hold_off", today)
    audit.record(uow, "annual_return.files_kept" if keep else "annual_return.files_released", "annual_return", eid,
                 data={"fy": fy})  # fmt: skip


# ---- the daily task --------------------------------------------------------------------------------------------------


def _outcome_years(tx: Session, gstin: str) -> list[str]:
    return [r[0] for r in tx.execute(
        text(f"select distinct fy from filing.annual_return_events where {periods.BOUND} and gstin = :g"
             " and kind in ('filed', 'not_required') order by fy"),
        {"g": gstin},
    )]  # fmt: skip


def _count(n: int) -> str:
    return "1 file" if n == 1 else f"{n} files"


def _warn_owner(mail: Mailer, store: ObjectStore, business_id: uuid.UUID, user_id: uuid.UUID, today: date, origin: str,
                request_id: str) -> int:
    """This owner's warnings for every year with a planned date. Returns how many emails were queued."""
    principal = Principal(user_sub=None, request_id=request_id, user_id=user_id, business_id=business_id, role="owner")
    with unit_of_work(principal) as uow:
        tx = uow.tx
        profile = business.get_profile(tx)
        email = identity.own_email(tx)
        if profile is None or profile.gstin is None or not email:
            return 0
        final_days = int(value_on(tx, FINAL, today))
        name = business.display_name(tx) or profile.gstin
        queued = 0
        for fy in _outcome_years(tx, profile.gstin):
            p = plan(tx, store, business_id, profile.gstin, fy, today)
            if p.delete_on is None or not p.files:
                continue
            last = (p.delete_on - today).days <= final_days
            kind = "warned_final" if last else "warned_first"
            if _insert(tx, profile.gstin, fy, kind, today, delete_on=p.delete_on, files=len(p.files)) is None:
                continue
            # A final warning that goes out late still gives the full notice: the deletion waits for it (`_due`).
            when = max(p.delete_on, today + timedelta(days=final_days)) if last else p.delete_on
            send_after_commit(uow, mail, TEMPLATE, email, {
                "business_name": name,
                "fy": f"FY {fy}",
                "files": _count(len(p.files)),
                "delete_on": f"{when:%d-%m-%Y}",
                "link": f"{origin}/b/{business_id}/annual-returns/{fy}",
            })  # fmt: skip
            queued += 1
        return queued


def _due(p: Plan, owners: list[uuid.UUID], today: date, final_days: int) -> bool:
    """True when the year's files may go today: the planned date has come and every owner's final warning for that date
    is old enough."""
    if p.delete_on is None or not p.files or today < p.delete_on:
        return False
    warned = {e.user_id: e.on_date for e in p.events if e.kind == "warned_final" and e.delete_on == p.delete_on}
    return all(u in warned and (today - warned[u]).days >= final_days for u in owners)


def _mark_missing(tx: Session, store: ObjectStore, business_id: uuid.UUID, fy: str) -> int:
    from app.modules.imports.interface import mark_raw_files_missing  # here: imports.interface imports filing at load

    start, end = annual.year_of(fy)
    return mark_raw_files_missing(tx, start, end, [o.key for o in store.list_objects(business_id, AREA)])


def _delete(store: ObjectStore, business_id: uuid.UUID, owners: list[uuid.UUID], today: date, request_id: str) -> int:
    """Delete the files of every year that is due, as the system inside the business. Returns how many files went."""
    principal = Principal(user_sub=None, request_id=request_id, business_id=business_id, role="owner")
    with unit_of_work(principal) as uow:
        tx = uow.tx
        profile = business.get_profile(tx)
        if profile is None or profile.gstin is None:
            return 0
        final_days = int(value_on(tx, FINAL, today))
        total = 0
        for fy in _outcome_years(tx, profile.gstin):
            # Both locks first, then the plan: nothing read before them decides a delete (see `_lock`).
            _lock(tx, profile.gstin, fy)
            annual.lock_year(tx, profile.gstin, fy)
            p = plan(tx, store, business_id, profile.gstin, fy, today)
            if p.delete_on is not None and today >= p.delete_on and not p.files:
                # Nothing stored for a year whose date has passed: if an earlier run deleted the files and then failed
                # before it could record that, the upload rows still offer them. Mark those rows now.
                _mark_missing(tx, store, business_id, fy)
                continue
            if not _due(p, owners, today, final_days):
                continue
            keys = []
            for o in p.files:
                try:
                    store.delete(business_id, o.key)
                    keys.append(o.key)
                except Exception as exc:  # the rest still go and are recorded; this one is tried again tomorrow
                    log.error("annual file cleanup could not delete a file of business %s: %s", business_id,
                              type(exc).__name__)  # fmt: skip
            if not keys:
                continue
            from app.modules.imports.interface import mark_raw_files_deleted  # here: imports.interface imports filing at load

            mark_raw_files_deleted(tx, keys)
            eid = _insert(tx, profile.gstin, fy, "deleted", today, delete_on=p.delete_on, files=len(keys), user=False)
            audit.record(uow, "annual_return.files_deleted", "annual_return", eid, data={"fy": fy, "files": len(keys)})
            total += len(keys)
        return total


def run(mail: Mailer, store: ObjectStore, today: date, origin: str, request_id: str) -> dict:
    """Today's warnings and deletions. One business's failure is logged and the rest carry on."""
    with unit_of_work(Principal(user_sub=None, request_id=request_id)) as uow:
        if not enabled(uow.tx, today):
            return {"enabled": False}
        pairs = identity.due_reminder_owners(uow.tx)  # every active owner of every active business
    owners: dict[uuid.UUID, list[uuid.UUID]] = {}
    for business_id, user_id in pairs:
        owners.setdefault(business_id, []).append(user_id)
    warned = deleted = failed = 0
    for business_id, users in owners.items():
        try:
            for user_id in users:
                warned += _warn_owner(mail, store, business_id, user_id, today, origin, request_id)
            deleted += _delete(store, business_id, users, today, request_id)
        except Exception as exc:  # the class only: a message can carry row values
            log.error("annual file cleanup failed for business %s: %s", business_id, type(exc).__name__)
            failed += 1
    log.info("annual file cleanup: %d businesses, %d warnings queued, %d files deleted, %d failed", len(owners), warned,
             deleted, failed)  # fmt: skip
    return {"enabled": True, "businesses": len(owners), "warned": warned, "deleted": deleted, "failed": failed}
