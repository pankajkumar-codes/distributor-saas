"""Due-date reminder emails (issue #616, D-143, docs/DUE_REMINDERS.md).

Once a day the worker runs `run` (EventBridge task `due_reminders`, 09:00 IST). For each active owner of each active
business it opens that business's own unit of work, as that owner, so row-level security holds for every read and
write, and looks at the returns "Your GST filing" would list (the same rules as the client view, D-106 and D-135):
- a return not filed, skipped or (an IFF) marked submitted, due in SOON_DAYS days or fewer: one "soon" email;
- the same return once it is past its due date, up to OVERDUE_DAYS days: one "overdue" email.
A filing.due_reminders row per owner, return and kind is written in the transaction that queues the email, so a
second run sends nothing more. An owner who turned reminders off for themselves (#622, Settings > Email reminders)
gets nothing, and nothing is claimed for them. An old overdue return (more than OVERDUE_DAYS days) never starts a reminder, so
switching the feature on does not mail a backlog.

Off until refdata `filing.due_reminders.enabled` is true; while off, nothing is read or sent.

Logs carry IDs and counts only, never a name, a GSTIN or an email.
"""

import logging
import uuid
from datetime import date

from sqlalchemy import text

from app.modules.business import interface as business
from app.modules.identity import interface as identity
from app.modules.refdata import RefdataMissing, value_on
from platform_common.ids import uuid7
from platform_common.mailer import Mailer, send_after_commit
from platform_common.uow import Principal, unit_of_work

from .client_status import pending_periods

log = logging.getLogger("app.filing.reminders")

FLAG = "filing.due_reminders.enabled"
SOON_DAYS = 3
OVERDUE_DAYS = 7
TEMPLATE = "return_due"

_CLAIM = text(
    "insert into filing.due_reminders"
    " (id, business_id, user_id, gstin, form, period_start, period_end, kind, due_date)"
    " values (:id, nullif(current_setting('app.tenant_id', true), '')::uuid,"
    "         nullif(current_setting('app.user_id', true), '')::uuid, :gstin, :form, :start, :end, :kind, :due)"
    " on conflict (business_id, user_id, gstin, form, period_start, period_end, kind) do nothing returning id"
)


def enabled(tx, today: date) -> bool:
    """The switch. No row on `today` counts as off."""
    try:
        return value_on(tx, FLAG, today) is True
    except RefdataMissing:
        return False


def kind_on(due: date | None, today: date) -> str | None:
    """'soon', 'overdue' or None (no reminder today) for a return due on `due`."""
    if due is None:
        return None
    days = (due - today).days
    if 0 <= days <= SOON_DAYS:
        return "soon"
    if -OVERDUE_DAYS <= days < 0:
        return "overdue"
    return None


def _when(due: date, today: date) -> tuple[str, str]:
    """(the subject's ending, the body's due sentence)."""
    days = (due - today).days
    if days < 0:
        return "overdue", f"was due on {due:%d-%m-%Y} and is not marked filed in Kartaa yet"
    when = "due today" if days == 0 else "due tomorrow" if days == 1 else f"due in {days} days"
    return when, f"is due on {due:%d-%m-%Y}"


def _for_owner(mail: Mailer, business_id: uuid.UUID, user_id: uuid.UUID, today: date, origin: str,
               request_id: str) -> int:
    principal = Principal(user_sub=None, request_id=request_id, user_id=user_id, business_id=business_id, role="owner")
    with unit_of_work(principal) as uow:
        tx = uow.tx
        profile = business.get_profile(tx)
        if profile is None or profile.gstin is None:
            return 0  # no GSTIN, no returns
        if not identity.own_due_reminders_on(tx):
            return 0  # this owner turned them off (#622)
        email = identity.own_email(tx)
        if not email:
            return 0
        name = business.display_name(tx) or profile.gstin
        queued = 0
        for ret, start, end in pending_periods(tx, profile.gstin, today):
            kind = kind_on(ret.due_date, today)
            if kind is None:
                continue
            claimed = tx.execute(_CLAIM, {"id": uuid7(), "gstin": profile.gstin, "form": ret.form, "start": start,
                                          "end": end, "kind": kind, "due": ret.due_date}).scalar()
            if claimed is None:
                continue  # this owner already had this reminder
            when, due_line = _when(ret.due_date, today)
            send_after_commit(uow, mail, TEMPLATE, email, {
                "business_name": name,
                "form_name": ret.form_name,
                "period_label": ret.period_label,
                "when": when,
                "due_line": due_line,
                "link": f"{origin}/b/{business_id}/filing",
                "settings_link": f"{origin}/b/{business_id}/settings/reminders",
            })
            queued += 1
        return queued


def run(mail: Mailer, today: date, origin: str, request_id: str) -> dict:
    """Queue today's reminders. One owner's failure is logged and the rest carry on; the counts say what happened."""
    with unit_of_work(Principal(user_sub=None, request_id=request_id)) as uow:
        if not enabled(uow.tx, today):
            return {"enabled": False}
        owners = identity.due_reminder_owners(uow.tx)
    sent = failed = 0
    for business_id, user_id in owners:
        try:
            sent += _for_owner(mail, business_id, user_id, today, origin, request_id)
        except Exception as exc:  # the class only: a message can carry row values
            log.error("due reminders failed for business %s owner %s: %s", business_id, user_id, type(exc).__name__)
            failed += 1
    log.info("due reminders: %d owners, %d emails queued, %d failed", len(owners), sent, failed)
    return {"enabled": True, "owners": len(owners), "sent": sent, "failed": failed}
