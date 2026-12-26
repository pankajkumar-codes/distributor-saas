"""Sign-up and its verify step (LLD-1 §5.1, §5.2).

Each step runs in its own short transaction, in this order, because the Lambda pool
has one connection and a counted try must survive a later failure:
  rate.hit (own tx) -> tx 1 check the code (committed whatever happens)
  -> Cognito create user + sign in -> tx 2 consume, create user, open session, audit.
A failure after tx 1 leaves the code claimed; the claim lapses after 60 s and the user
can retry while the code lasts.

Replies that say "uniform" are the same in every branch (AC-2): sign-up always
answers 202 and always computes one HMAC, and verify answers code_not_accepted for
a wrong, expired, voided, claimed or already-registered code alike.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import date, timedelta

import jwt
from sqlalchemy import text

from platform_common import audit, rate
from platform_common.authprovider import AuthProvider, AuthRefused
from platform_common.errors import AppError
from platform_common.ids import uuid7
from platform_common.mailer import Mailer, send_after_commit
from platform_common.uow import Principal, unit_of_work

from .. import codes
from ..interface import session_key_from_claims
from . import consent, limits
from .account_mail import send_account_mail
from .came_from import CameFrom
from .passwords import cached_policy, check_password
from .sessions import open_session

HOUR = timedelta(hours=1)
log = logging.getLogger(__name__)


class CodeNotAccepted(AppError):
    status = 400
    code = "code_not_accepted"

    def __init__(self):
        super().__init__(message="the code is wrong or has expired; ask for a new one")


@dataclass(frozen=True)
class CodeTerms:
    """What the screen tells the user about the code it just sent (the same for every email)."""

    ttl_minutes: int
    max_tries: int


@dataclass(frozen=True)
class SignedUp:
    user_id: uuid.UUID
    email: str
    access_token: str
    refresh_token: str
    expires_in: int


def normalise(email: str) -> str:
    return email.strip().lower()


def _public(request_id: str) -> Principal:
    return Principal(user_sub=None, request_id=request_id)


def _belongs(uow, email: str, staff: bool) -> bool:
    """Whether this email may sign up here: on the team address only an invited one, on the site none of the company's."""
    ask = "select identity.auth_staff_invited(:e)" if staff else "select not identity.auth_staff_email(:e)"
    return bool(uow.tx.execute(text(ask), {"e": email}).scalar())


def request_code(
    email: str, password: str, ip: str, request_id: str, mail: Mailer, today: date, *, staff: bool = False
) -> CodeTerms:
    """§5.1. Mails a code to a new email, or a sign-in hint to a registered one. The password the person typed is
    checked first, before anything is counted or sent: a weak one is refused here, with every unmet rule listed, and
    no code goes out. It is not kept; the sign-up is finished by `verify`, which checks it again.

    `staff`: the request came from the team address, where only an email the owner has invited gets a code (D-187). On
    the site a company email gets none. Either way the reply is the same, so neither page says who is on the team."""
    email = normalise(email)
    check_password(password, cached_policy(today, request_id))
    lim = limits.read(
        (
            "auth.code_requests_per_email_per_hour",
            "auth.code_requests_per_ip_per_hour",
            "auth.code_ttl_minutes",
            "auth.code_max_tries",
        ),
        today,
        request_id,
    )
    rate.hit(rate.bucket("code_request:email", email), lim["auth.code_requests_per_email_per_hour"], HOUR)
    rate.hit(rate.bucket("code_request:ip", ip), lim["auth.code_requests_per_ip_per_hour"], HOUR)
    # The same in both branches, so the reply doesn't tell a registered email from a new one.
    terms = CodeTerms(lim["auth.code_ttl_minutes"], lim["auth.code_max_tries"])
    code = codes.new_code()
    digest = codes.code_hmac("signup", email, code)
    with unit_of_work(_public(request_id)) as uow:
        if not _belongs(uow, email, staff):
            uow.tx.execute(text("select pg_advisory_xact_lock(hashtextextended('signup:' || :e, 0))"), {"e": email})
            return terms
        if uow.tx.execute(text("select identity.auth_user_by_email(:e)"), {"e": email}).scalar() is not None:
            # The same advisory lock auth_issue_code takes, so both branches do
            # comparable work (Staff 2, #33).
            uow.tx.execute(text("select pg_advisory_xact_lock(hashtextextended('signup:' || :e, 0))"), {"e": email})
            send_after_commit(uow, mail, "already_registered", email, {})
            return terms
        uow.tx.execute(
            text("select identity.auth_issue_code(:i, 'signup', :e, :h, :t, :m)"),
            {
                "i": uuid7(),
                "e": email,
                "h": digest,
                "t": timedelta(minutes=terms.ttl_minutes),
                "m": terms.max_tries,
            },
        )
        send_account_mail(uow, mail, "signup_code", email, {"code": code, "minutes": str(terms.ttl_minutes)})
        if not staff:
            _count_step(uow, "code_sent", today, request_id)
    return terms


def _count_step(uow, step: str, day: date, request_id: str) -> None:
    """A daily count for the team's sign-up funnel, in a savepoint: a failure is logged and never stops the sign-up."""
    try:
        with uow.tx.begin_nested():
            uow.tx.execute(text("select identity.auth_count_signup_step(:s, :d)"), {"s": step, "d": day})
    except Exception:  # statistics only
        log.exception("count_signup_step failed", extra={"request_id": request_id})


def _note_came_from(uow, came: CameFrom, request_id: str) -> None:
    """Where the new customer came from, once, in a savepoint: a failure is logged and never stops the sign-up."""
    try:
        with uow.tx.begin_nested():
            uow.tx.execute(
                text("select identity.auth_note_signup_source(:so, :me, :ca, :re, :st)"),
                {"so": came.source, "me": came.medium, "ca": came.campaign, "re": came.referrer, "st": came.start},
            )
    except Exception:  # statistics only
        log.exception("note_signup_source failed", extra={"request_id": request_id})


def verify(email: str, code: str, password: str, ip: str, request_id: str, idp: AuthProvider, today: date,
           *, staff: bool = False, terms_version: str | None = None, tips: bool = False,
           came_from: CameFrom | None = None) -> SignedUp:
    """§5.2. Raises Invalid("terms_required" or "password_weak"), RateLimited or CodeNotAccepted.

    `terms_version` and `tips` are the two boxes on the sign-up page (#833). A company account has neither box: it is
    not a customer, and it never gets tips and offers. `came_from` (customers only) is kept for the team's Acquisition
    dashboard; it never changes the answer."""
    email = normalise(email)
    if not staff:
        terms_version = consent.check_terms(terms_version)  # before the code, so it spends no try
    check_password(password, cached_policy(today, request_id))  # before the code, so a weak password spends no try (RM3-6)
    lim = limits.read(("auth.code_checks_per_ip_per_hour", "auth.session_max_days"), today, request_id)
    rate.hit(rate.bucket("code_check:ip", ip), lim["auth.code_checks_per_ip_per_hour"], HOUR)
    digest = codes.code_hmac("signup", email, code)
    with unit_of_work(_public(request_id)) as uow:  # tx 1: committed whatever the answer
        code_id = uow.tx.execute(
            text("select identity.auth_check_code('signup', :e, :h)"), {"e": email, "h": digest}
        ).scalar()
        # Again, before the provider is touched: the invitation may be gone, or new, since the code was sent.
        belongs = _belongs(uow, email, staff)
    if code_id is None or not belongs:
        raise CodeNotAccepted()

    try:
        sub = idp.create_user(email, password)
    except AuthRefused as e:
        if e.code != "user_exists":
            raise
        # An earlier verify created the Cognito user and then failed before tx 2
        # (HLD §6.1). Only reachable with a valid claimed code, which proves the caller
        # holds the inbox. An invitee whose Cognito user an invitation pre-created
        # (invites.CognitoSender) and who signs up instead of accepting comes here too,
        # by design: the code proves the same thing.
        sub = idp.get_sub(email)
        idp.set_password(sub, password)
    tokens = idp.initiate_auth(email, password)  # a new user has no TOTP yet
    # Straight from the provider over our own server call, so the claims are trusted.
    claims = jwt.decode(tokens.access_token, options={"verify_signature": False})
    key = session_key_from_claims(claims)  # the same key the resolver will look up (L1-6)
    if key is None or not isinstance(claims.get("auth_time"), (int, float)):
        raise RuntimeError("the provider's access token names no session key or auth_time")

    user_id = uuid7()
    with unit_of_work(_public(request_id)) as uow:  # tx 2
        if not uow.tx.execute(text("select identity.auth_consume_code(:c)"), {"c": code_id}).scalar():
            raise CodeNotAccepted()
        uow.tx.execute(text("select identity.auth_create_user(:i, :s, :e)"), {"i": user_id, "s": sub, "e": email})
        uow.become_user(user_id, sub)
        open_session(uow, user_id, key, claims["auth_time"], lim["auth.session_max_days"])
        audit.record(uow, "auth.signup", "user", user_id, user_level=True)
        if not staff:
            consent.record_signup(uow, terms_version, tips)
            if came_from is not None:
                _note_came_from(uow, came_from, request_id)
        else:
            role = uow.tx.execute(text("select identity.auth_staff_join(:i)"), {"i": user_id}).scalar()
            if role is None:  # cancelled or expired this moment: nothing above is kept
                raise CodeNotAccepted()
            audit.record(uow, "staff.joined", "user", user_id, data={"role": role}, user_level=True)
    return SignedUp(user_id, email, tokens.access_token, tokens.refresh_token, tokens.expires_in)
