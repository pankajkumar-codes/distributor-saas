"""Delete my login (issue #699 part 4, docs/ACCOUNT_CLOSURE.md).

A signed-in user who owns no open business deletes their own login, on the caller's me_uow:
  switch (account.closure.enabled and account.data_export.enabled, the same switches as closing) -> fresh sign-in
  (auth.stepup_minutes) -> the typed email matches -> identity.auth_delete_my_login (memberships deactivated and
  stripped, sessions revoked, the user row made anonymous) -> audit auth.login_deleted (user level, no email) ->
  the provider user deleted, still inside the transaction, so a provider failure leaves everything as it was ->
  after commit: a login_deleted email to the old address.
"""

from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.modules.refdata import RefdataMissing, value_on
from platform_common import audit
from platform_common.auth import Caller
from platform_common.authprovider import AuthProvider
from platform_common.errors import Conflict, Deny, Invalid
from platform_common.mailer import Mailer, send_after_commit
from platform_common.uow import UnitOfWork

from ..interface import require_recent_sign_in

SWITCHES = ("account.data_export.enabled", "account.closure.enabled")


def enabled(tx, today: date) -> bool:
    try:
        return all(value_on(tx, key, today) is True for key in SWITCHES)
    except RefdataMissing:
        return False


def delete_my_login(uow: UnitOfWork, caller: Caller, idp: AuthProvider, mail: Mailer, now: datetime, today: date,
                    confirm_email: str) -> None:
    if not enabled(uow.tx, today):
        raise Deny("not_found")
    require_recent_sign_in(uow.tx, caller, now, today, "delete your login")
    mine = uow.tx.execute(text(
        "select email from identity.users where id = nullif(current_setting('app.user_id', true), '')::uuid"
    )).scalar()
    if mine is None or confirm_email.strip().casefold() != mine.strip().casefold():
        raise Invalid("email_mismatch", "type your email exactly as you sign in with it", field="confirm_email")
    try:
        with uow.tx.begin_nested():
            done = uow.tx.execute(text("select user_id, old_sub, old_email from identity.auth_delete_my_login()")).first()
    except DBAPIError as e:
        reason = str(getattr(e.orig, "diag", None) and e.orig.diag.message_primary or "")
        if reason == "owns_business":
            raise Conflict("owns_business", "close your businesses or hand them to another owner first") from None
        if reason == "support_user":
            raise Deny("not_found") from None
        raise
    if done is None:
        raise Deny("session_invalid")
    audit.record(uow, "auth.login_deleted", "user", done.user_id, user_level=True)
    idp.delete_user(done.old_sub)  # inside the transaction: if the provider refuses, nothing above is kept
    send_after_commit(uow, mail, "login_deleted", done.old_email, {})
