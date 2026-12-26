"""Accepting the terms, and agreeing to tips and offers (issue #833).

The words here are the words on the screen (web/src/consent.ts and OPERATOR.version in web/src/screens/legal/
legalContent.ts); tests/tools/test_consent_wording.py fails when the two differ. They are stored with each answer, so
the record says what the person was shown.
"""

from sqlalchemy import text

from platform_common import audit
from platform_common.errors import AppError, Invalid
from platform_common.ids import uuid7
from platform_common.uow import UnitOfWork

# Every published version of the terms and privacy policy, newest last. An older one is still accepted, because a
# sign-up page opened before a deploy shows, and so records, the older text.
TERMS_VERSIONS = ("2026-12-26",)
TERMS_WORDING = "I agree to the Terms of use and Privacy policy."
TIPS_SIGNUP = "Email me GST tips, new features and offers. Optional, and you can stop them any time in Settings."
TIPS_SETTINGS = "GST tips, new features and offers from Kartaa, by email."


class NotForCompanyAccounts(AppError):
    status = 403
    code = "forbidden"

    def __init__(self):
        super().__init__(message="company accounts don't get tips and offers")


def check_terms(version: str | None) -> str:
    """The version accepted, or a refusal: no account is made without it."""
    if version not in TERMS_VERSIONS:
        raise Invalid(
            "terms_required", "agree to the Terms of use and Privacy policy to create your account",
            field="terms_version",
        )
    return version


def _add(uow: UnitOfWork, kind: str, agreed: bool, wording: str, source: str, version: str | None = None) -> None:
    uow.tx.execute(
        text("insert into identity.consents (id, user_id, kind, agreed, wording, version, source)"
             " values (:i, :u, :k, :a, :w, :v, :s)"),
        {"i": uuid7(), "u": uow.principal.user_id, "k": kind, "a": agreed, "w": wording, "v": version, "s": source},
    )


def _set_tips(uow: UnitOfWork, on: bool) -> bool:
    return bool(uow.tx.execute(
        text("update identity.users set tips_opt_in = :on where id = :i and tips_opt_in <> :on"),
        {"on": on, "i": uow.principal.user_id},
    ).rowcount)


def record_signup(uow: UnitOfWork, terms_version: str, tips: bool) -> None:
    """Both answers from the sign-up page, in the transaction that makes the account."""
    _add(uow, "terms", True, TERMS_WORDING, "signup", terms_version)
    _add(uow, "tips", tips, TIPS_SIGNUP, "signup")
    _set_tips(uow, tips)


def set_tips(uow: UnitOfWork, on: bool) -> None:
    """PUT /me/tips. Recorded and audited when it changes; setting what is already set writes nothing."""
    company = uow.tx.execute(
        text("select is_support or identity.auth_staff_email(email) from identity.users where id = :i"),
        {"i": uow.principal.user_id},
    ).scalar()
    if company:
        raise NotForCompanyAccounts()
    if _set_tips(uow, on):
        _add(uow, "tips", on, TIPS_SETTINGS, "settings")
        audit.record(uow, "auth.tips_on" if on else "auth.tips_off", "user", uow.principal.user_id, user_level=True)
