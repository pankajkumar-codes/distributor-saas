"""Signed-in routes that need no business yet (LLD-1 §5.9, §5.10), on me_uow.

S1-d1 adds GET /me/businesses and POST /b, S1-c3 POST /me/sessions/revoke-all, S1-c4
GET and PATCH /me and POST /me/password, S1-c4b TOTP enrolment.
"""

from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy import text
from pydantic import BaseModel, Field, field_validator

from app.modules.business.interface import NewBusinessProfile
from app.modules.refdata import RefdataMissing, value_on
from platform_common.authprovider import AuthProvider
from platform_common.auth import current_caller
from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny, request_id
from platform_common.idempotency import run_once
from platform_common.mailer import Mailer
from platform_common.uow import MeUoW

from . import demo_hint
from .api_auth import clear_refresh_cookie, cookie_site, error_responses
from .interface import create_business, list_my_businesses
from .providers import auth_provider, mailer
from .service import account, consent, delete_login, sessions, totp

router = APIRouter(tags=["me"])


class MyBusiness(BaseModel):
    business_id: str
    display_name: str
    gstin: str | None
    role: Literal["owner", "admin", "billing", "ca"]
    closing: bool = False  # issue #699: the owner asked to close it; read only until erased or undone


class Features(BaseModel):
    """Switches the SPA reads to show or hide a screen; the server still refuses the routes while one is off."""

    client_workspace: bool = False  # refdata workspace.clients.enabled: the client view (D-135)
    # The rest only decide which Help answers show (#615): each module still refuses its own routes while off.
    live_invoices: bool = False  # sales.finalize.enabled and sales.finalize.live: live numbering can be turned on
    payments: bool = False  # payments.enabled (D-137)
    gstr2b: bool = False  # purchases.gstr2b.enabled (D-136)
    signature: bool = False  # invoice.signature.enabled (D-138)
    bill_reader: bool = False  # imports.purchase.ai_reader_enabled (D-134)
    amazon_returns: bool = False  # every Amazon MTR profile's treatment_confirmed: Amazon rows can go into a return
    due_reminders: bool = False  # filing.due_reminders.enabled (D-143): shows the owner's on/off setting (#622)
    data_export: bool = False  # account.data_export.enabled (#699): the "Download all your data" card
    account_closure: bool = False  # account.closure.enabled (#699): Close this business
    annual_return: bool = False  # filing.gstr9.enabled (#706): the Annual return (GSTR-9) screens
    annual_files: bool = False  # and annual.uploads.delete.enabled: a year's uploads go after its annual return


# Each Features field and the refdata switches that must all be true for it (a missing row counts as off).
FEATURE_SWITCHES: dict[str, tuple[str, ...]] = {
    "client_workspace": ("workspace.clients.enabled",),
    "live_invoices": ("sales.finalize.enabled", "sales.finalize.live"),
    "payments": ("payments.enabled",),
    "gstr2b": ("purchases.gstr2b.enabled",),
    "signature": ("invoice.signature.enabled",),
    "bill_reader": ("imports.purchase.ai_reader_enabled",),
    "amazon_returns": (
        "imports.profile.amazon_mtr_b2c_v1.treatment_confirmed",
        "imports.profile.amazon_mtr_b2b_v1.treatment_confirmed",
    ),
    "due_reminders": ("filing.due_reminders.enabled",),
    "data_export": ("account.data_export.enabled",),
    "account_closure": ("account.data_export.enabled", "account.closure.enabled"),
    "annual_return": ("filing.gstr9.enabled",),
    "annual_files": ("filing.gstr9.enabled", "annual.uploads.delete.enabled"),
}


def _on(tx, key: str, today) -> bool:
    try:
        return value_on(tx, key, today) is True
    except RefdataMissing:
        return False


def features_on(tx, today) -> Features:
    return Features(**{name: all(_on(tx, k, today) for k in keys) for name, keys in FEATURE_SWITCHES.items()})


class MyBusinessesOut(BaseModel):
    businesses: list[MyBusiness]
    # Support staff hold no memberships (AC2-14): the SPA asks GET /support/grants instead.
    is_support: bool = False
    features: Features = Features()


class MeUser(BaseModel):
    id: str
    email: str
    name: str | None
    totp_enabled: bool
    is_support: bool = False  # the SPA lands support staff on /support (LLD-2 §6.2)
    # When the person last said "Not now" to Home's prompt to turn on two-step sign-in; the SPA snoozes it from there.
    totp_nudge_dismissed_at: datetime | None = None
    # Due-date reminder emails for the businesses this person owns (#622); on unless they turned them off.
    due_reminders: bool = True
    # Tips and offers by email (#833): off unless the person agreed, at sign-up or in Settings.
    tips: bool = False


class MeMembership(MyBusiness):
    permissions: list[str]  # from the permissions matrix, so the SPA hides what the role can't do


class MeOut(BaseModel):
    user: MeUser
    memberships: list[MeMembership]


class NameBody(BaseModel):
    name: str | None = Field(max_length=100)

    @field_validator("name")
    @classmethod
    def _blank_is_none(cls, v: str | None) -> str | None:
        v = (v or "").strip()
        if not v.isprintable():  # control characters, line breaks, other invisible marks
            raise ValueError("use letters, numbers, spaces and punctuation only")
        return v or None


class PasswordBody(BaseModel):
    current_password: str = Field(max_length=1024)
    new_password: str = Field(max_length=1024)  # the policy's own limit gives the friendly error


class DueRemindersBody(BaseModel):
    on: bool


class TipsBody(BaseModel):
    on: bool
    asked: bool | None = None  # true: the answer to the one question on Home (#839), not the switch in Settings


class TotpSecretOut(BaseModel):
    secret: str  # for the QR code only; never logged or stored by us


class TotpCodeBody(BaseModel):
    code: str = Field(max_length=16)


def _access_token(request: Request) -> str:
    """The caller's own access token, for the provider calls that take one."""
    bearer = request.headers.get("authorization", "")
    if not bearer.lower().startswith("bearer "):
        raise Deny("session_invalid")
    return bearer[7:].strip()


def _me_out(me: account.Me) -> MeOut:
    return MeOut(
        user=MeUser(
            id=str(me.user_id), email=me.email, name=me.name, totp_enabled=me.totp_enabled, is_support=me.is_support,
            totp_nudge_dismissed_at=me.totp_nudge_dismissed_at, due_reminders=me.due_reminders,
            tips=me.tips,
        ),
        memberships=[
            MeMembership(
                business_id=str(m.business_id),
                display_name=m.display_name,
                gstin=m.gstin,
                role=m.role,
                permissions=m.permissions,
            )
            for m in me.memberships
        ],
    )


class NewBusinessOut(BaseModel):
    business_id: str
    warnings: list[str]  # pan_shape, gstin_not_z, address_state_mismatch


@router.get("/me")
def me(uow: MeUoW) -> MeOut:
    return _me_out(account.get_me(uow))


@router.patch("/me")
def set_my_name(body: NameBody, uow: MeUoW) -> MeOut:
    return _me_out(account.set_name(uow, body.name))


@router.post("/me/totp-nudge/dismiss", status_code=204)
def dismiss_totp_nudge(uow: MeUoW) -> None:
    """"Not now" on Home's prompt to turn on two-step sign-in (security audit item 10). Two-step stays optional."""
    account.dismiss_totp_nudge(uow)


@router.put("/me/due-reminders", status_code=204)
def set_due_reminders(body: DueRemindersBody, uow: MeUoW) -> None:
    """Due-date reminder emails on or off for the caller, for every business they own (#622). Kept even while the
    reminders themselves are switched off, so the choice holds when they are switched on."""
    account.set_due_reminders(uow, body.on)


@router.put("/me/tips", status_code=204, responses=error_responses(403))
def set_tips(body: TipsBody, uow: MeUoW) -> None:
    """Tips and offers by email on or off for the caller (#833). 403 for a company account."""
    consent.set_tips(uow, body.on, asked=body.asked is True)


@router.post("/me/password", status_code=204, responses=error_responses(401, 422, 429))
def change_password(
    body: PasswordBody,
    request: Request,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """§5.9. Every session ends, this one included: the SPA goes to sign-in. Not on
    me_uow, because rate.hit runs before the first transaction (service/account.py)."""
    account.change_password(
        current_caller(request),
        _access_token(request),
        body.current_password,
        body.new_password,
        request_id(request),
        idp,
        mail,
        clock.today(),
    )
    done = Response(status_code=204)
    clear_refresh_cookie(done, cookie_site(request))
    return done


@router.post("/me/totp/setup", responses=error_responses(409))
def totp_setup(
    request: Request,
    uow: MeUoW,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
) -> TotpSecretOut:
    """§5.9. The SPA draws otpauth://totp/<app>:<email>?secret=…&issuer=<app>."""
    token = _access_token(request)
    secret = totp.setup(uow, token, idp)
    demo_hint.print_two_step_code(idp, mail, access_token=token)  # local demo only; a no-op anywhere else
    return TotpSecretOut(secret=secret)


@router.post("/me/totp/confirm", status_code=204, responses=error_responses(409, 422))
def totp_confirm(
    body: TotpCodeBody,
    request: Request,
    uow: MeUoW,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
):
    totp.confirm(uow, _access_token(request), body.code, idp, mail)
    return Response(status_code=204)


@router.delete("/me/totp", status_code=204, responses=error_responses(409))
def totp_remove(
    request: Request,
    uow: MeUoW,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """§5.9. 409 reauth_required unless the caller signed in within auth.stepup_minutes."""
    totp.remove(uow, current_caller(request), idp, mail, clock.now(), clock.today())
    return Response(status_code=204)


class DeleteLoginBody(BaseModel):
    confirm_email: str = Field(max_length=254)


@router.post("/me/delete-login", status_code=204, responses=error_responses(404, 409, 422))
def delete_my_login(
    body: DeleteLoginBody,
    request: Request,
    uow: MeUoW,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """Delete my login (issue #699 part 4). 409 owns_business while the caller owns an open business, 409
    reauth_required unless they signed in within auth.stepup_minutes. Every session ends: the SPA goes to sign-in."""
    delete_login.delete_my_login(uow, current_caller(request), idp, mail, clock.now(), clock.today(),
                                 body.confirm_email)
    done = Response(status_code=204)
    clear_refresh_cookie(done)
    return done


@router.get("/me/businesses")
def my_businesses(uow: MeUoW, clock: Annotated[Clock, Depends(get_clock)]) -> MyBusinessesOut:
    is_support = bool(
        uow.tx.execute(
            text("select is_support from identity.users where id = :me"), {"me": uow.principal.user_id}
        ).scalar()
    )
    features = features_on(uow.tx, clock.today())
    uow.become_read_only()
    return MyBusinessesOut(
        businesses=[
            MyBusiness(business_id=str(m.business_id), display_name=m.display_name, gstin=m.gstin, role=m.role,
                       closing=m.closing)
            for m in list_my_businesses(uow.tx, uow.principal.user_id)
        ],
        is_support=is_support,
        features=features,
    )


@router.post("/b", status_code=201, response_model=NewBusinessOut)
def new_business(
    body: NewBusinessProfile,
    request: Request,
    uow: MeUoW,
    clock: Annotated[Clock, Depends(get_clock)],
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    def create() -> dict:
        created = create_business(uow, body, today=clock.today())
        return {"business_id": str(created.business_id), "warnings": created.warnings}

    # Scoped to the user (LLD-0 §3.8): a retry returns the first answer and creates nothing.
    return run_once(
        uow.tx,
        uow.principal.user_id,
        idempotency_key,
        method=request.method,
        route=request.scope["route"].path,
        payload=body.model_dump(mode="json"),
        operation=create,
    )


@router.post("/me/sessions/revoke-all", status_code=204)
def revoke_all_sessions(uow: MeUoW, request: Request, idp: Annotated[AuthProvider, Depends(auth_provider)]):
    """§5.7 Sign out everywhere, this device included: the SPA goes to sign-in."""
    sessions.revoke_all(uow, idp)
    done = Response(status_code=204)
    clear_refresh_cookie(done, cookie_site(request))
    return done
