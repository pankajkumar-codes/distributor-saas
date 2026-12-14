"""Closing a business (issue #699, docs/ACCOUNT_CLOSURE.md, D-157).

What Pankaj asked for on 2026-12-14: the owner downloads everything first; a short exit survey; a retention offer
(a free month of filing, at most `account.offer.max_per_year` in any 12 months); our team can email or call before
anything is erased; and erasure runs by itself at the end of the window (his decision, no approval step).

    state   what the closing page shows: closing or not, the erase date, whether a recent download exists, the offer
    accept_offer   the owner stays: a retention credit is stored (Kartaa is free for now, D-074) and audited
    start   checks the switch, a sign-in within auth.stepup_minutes, a download finished within
            account.closure.export_max_age_days, the typed business name and the survey; then writes the request,
            turns the business to `closing`, audits, and mails the owner and support@ after commit
    undo    while closing: the business is active again, nothing is erased; mails the owner and support@

While closing, only owners can sign in (identity.resolve_principal), and only to read, download and undo
(permissions.WHILE_CLOSING). The reminder 7 days before and the erasure itself are part 3 of the issue.
"""

from datetime import datetime, timedelta

from app.modules.business import interface as business
from app.modules.identity import interface as identity
from app.modules.refdata import value_on
from platform_common import audit
from platform_common.auth import Caller
from platform_common.clock import IST
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.mail_templates import SUPPORT_EMAIL, origin
from platform_common.mailer import send_after_commit
from platform_common.uow import UnitOfWork

from . import export

ENABLED = "account.closure.enabled"
REASONS: dict[str, str] = {
    "too_expensive": "Too expensive",
    "missing_feature": "Missing a feature I need",
    "hard_to_use": "Too hard to use",
    "other_app": "Moving to another app or my CA's software",
    "business_closed": "Closing or pausing my business",
    "privacy": "Worried about my data",
    "other": "Something else",
    "prefer_not_to_say": "Prefer not to say",
}
COMMENT_MAX = 1000


def enabled(tx, today) -> bool:
    return export.enabled(tx, today) and value_on(tx, ENABLED, today) is True


def _int(uow: UnitOfWork, key: str, today) -> int:
    return int(value_on(uow.tx, key, today))


def _offer_available(uow: UnitOfWork, now: datetime, today) -> bool:
    return identity.closure.offers_since(uow, now - timedelta(days=365)) < _int(uow, "account.offer.max_per_year", today)


def _ist_date(at: datetime) -> str:
    return f"{at.astimezone(IST):%d-%m-%Y}"


def state(uow: UnitOfWork, now: datetime, today) -> dict:
    req = identity.closure.open_request(uow)
    max_age = timedelta(days=_int(uow, "account.closure.export_max_age_days", today))
    return {
        "closing": req is not None,
        "requested_at": req.requested_at if req else None,
        "erase_after": req.erase_after if req else None,
        "call_me": req.call_me if req else None,
        "download_ready": export.recent_ready(uow, now - max_age),
        "offer_available": req is None and _offer_available(uow, now, today),
        "offer_months": _int(uow, "account.offer.months", today),
        "window_days": _int(uow, "account.closure.window_days", today),
        "reasons": [{"code": k, "label": v} for k, v in REASONS.items()],
    }


def accept_offer(uow: UnitOfWork, now: datetime, today) -> dict:
    # Two accepts at once must not both count one earlier month and grant a third (Staff on #703).
    identity.closure.lock(uow)
    if identity.closure.open_request(uow) is not None:
        raise Conflict("already_closing", "undo the closing first")
    if not _offer_available(uow, now, today):
        raise Conflict("offer_not_available", "this business has had the most free months for this year")
    months = _int(uow, "account.offer.months", today)
    identity.closure.grant_offer(uow, months)
    audit.record(uow, "business.retention_offer_accepted", "business", uow.principal.business_id,
                 data={"months": months})
    return {"months": months}


def _one_line(value: str | None) -> str | None:
    if value is None:
        return None
    flat = " ".join(value.split())
    return flat or None


def start(uow: UnitOfWork, caller: Caller, now: datetime, today, *, reasons: list[str], comment: str | None,
          call_me: bool, phone: str | None, confirm_name: str, offer_shown: bool) -> dict:
    if identity.closure.open_request(uow) is not None:
        raise Conflict("already_closing", "this business is already closing")
    identity.require_recent_sign_in(uow.tx, caller, now, today, "close this business")
    codes = list(dict.fromkeys(reasons))
    if not codes or any(c not in REASONS for c in codes):
        raise Invalid("reasons_required", "choose at least one reason", field="reasons")
    comment = _one_line(comment)
    if comment is not None and len(comment) > COMMENT_MAX:
        raise Invalid("comment_too_long", f"at most {COMMENT_MAX} characters", field="comment")
    phone = _one_line(phone)
    if call_me and phone is None:
        raise Invalid("phone_required", "give a number to call", field="phone")
    name = business.display_name(uow.tx) or ""
    if confirm_name.strip().casefold() != name.strip().casefold() or not name.strip():
        raise Invalid("name_mismatch", "type the business name exactly as shown", field="confirm_name")
    max_age = timedelta(days=_int(uow, "account.closure.export_max_age_days", today))
    if not export.recent_ready(uow, now - max_age):
        raise Conflict("export_required", "download all your data first")
    req = identity.closure.start(uow, now, _int(uow, "account.closure.window_days", today), codes, comment,
                                 call_me, phone)
    b = uow.principal.business_id
    audit.record(uow, "business.closing_started", "business", b, data={
        "reasons": codes, "call_me": call_me, "offer_shown": offer_shown, "erase_after": req.erase_after.isoformat()})
    profile = business.get_profile(uow.tx)
    owner_email = identity.own_email(uow.tx)
    mail = identity.mailer()
    erase_on = _ist_date(req.erase_after)
    if owner_email:
        send_after_commit(uow, mail, "closure_started", owner_email, {
            "business_name": name, "erase_on": erase_on, "link": f"{origin()}/b/{b}/settings/data"})
    send_after_commit(uow, mail, "closure_requested_support", SUPPORT_EMAIL, {
        "business_name": name, "gstin": (profile.gstin if profile and profile.gstin else "no GSTIN"),
        "owner_email": owner_email or "unknown", "phone": phone or "not given", "call_me": "yes" if call_me else "no",
        "reasons": ", ".join(REASONS[c] for c in codes), "comment": comment or "none",
        "offer": "shown, not taken" if offer_shown else "not shown (limit reached)", "erase_on": erase_on})
    return {"erase_after": req.erase_after}


def undo(uow: UnitOfWork, now: datetime) -> None:
    identity.closure.undo(uow, now)
    b = uow.principal.business_id
    audit.record(uow, "business.closing_undone", "business", b)
    name = business.display_name(uow.tx) or "Your business"
    profile = business.get_profile(uow.tx)
    owner_email = identity.own_email(uow.tx)
    mail = identity.mailer()
    if owner_email:
        send_after_commit(uow, mail, "closure_undone", owner_email, {"business_name": name, "link": f"{origin()}/b/{b}"})
    send_after_commit(uow, mail, "closure_undone_support", SUPPORT_EMAIL, {
        "business_name": name, "gstin": (profile.gstin if profile and profile.gstin else "no GSTIN")})


def require_enabled(uow: UnitOfWork, today) -> None:
    if not enabled(uow.tx, today):
        raise Deny("not_found")
