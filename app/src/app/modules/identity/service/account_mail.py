"""The emails about a person's own login, in the version for their kind of account (#830).

A company account (D-187) signs in only on the team site, so its emails name the team account and link there. The kind
is read from the account, never from the site the request came from: a customer's email must not name the team site even
when the reset was asked for there, and a company account needs its links even when it asked on the customers' site.
"""

from sqlalchemy import text

from platform_common.mailer import Mailer, send_after_commit
from platform_common.uow import UnitOfWork

from ..sites import team_origin

TEAM_VERSION = {
    "signup_code": "team_setup_code",
    "reset_code": "team_reset_code",
    "reset_no_account": "team_reset_not_set_up",  # added by the owner, not set up yet
    "password_changed": "team_password_changed",
    "totp_on": "team_totp_on",
    "totp_off": "team_totp_off",
}


def send_account_mail(uow: UnitOfWork, mail: Mailer, template: str, email: str, params: dict[str, str]) -> None:
    team = TEAM_VERSION[template]
    if uow.tx.execute(text("select identity.auth_staff_email(:e)"), {"e": email}).scalar():
        template, params = team, {**params, "team": team_origin()}
    send_after_commit(uow, mail, template, email, params)
