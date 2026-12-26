"""/api/v1/auth/* (LLD-1 §5): public routes with no JWT authorizer.

Routes open their own short transactions (service/signup.py) instead of taking a
unit of work as a dependency, because rate.hit must commit before the first one opens.
Bodies are never logged. The refresh token goes only into an HttpOnly cookie scoped to
/api/v1/auth, and any route that sets or reads it first checks Origin (§5.6).
"""

import json
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from platform_common.authprovider import AuthProvider
from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny, Invalid, deny_response, request_id
from platform_common.mailer import Mailer

from . import demo_hint
from .providers import auth_provider, mailer
from .sites import APP, TEAM, Site, is_team, site_of
from .service import came_from, passwords, replace, reset, sessions, signin, signup, usage, visits

router = APIRouter(prefix="/auth", tags=["auth"])

REFRESH_COOKIE = APP.cookie  # the team address has its own (sites.py)
COOKIE_PATH = "/api/v1/auth"
COOKIE_MAX_AGE = 30 * 24 * 3600  # matches auth.session_max_days (30, BRD); the row ends the session itself


class EmailBody(BaseModel):
    email: str = Field(max_length=254)


class SignupBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)  # checked against the rules before a code is sent; never stored here


class CameFromBody(BaseModel):
    """Where the sign-up link came from (web/src/auth/cameFrom.ts). Every field is optional and is cut down to a short
    tag on the server; a value that doesn't fit is dropped, never refused (service/came_from.py)."""

    source: str | None = Field(default=None, max_length=300)
    medium: str | None = Field(default=None, max_length=300)
    campaign: str | None = Field(default=None, max_length=300)
    referrer: str | None = Field(default=None, max_length=300)
    start: str | None = Field(default=None, max_length=20)


class VerifyBody(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=16)
    password: str = Field(max_length=1024)  # the policy's own limit gives the friendly error
    # The two boxes on the sign-up page (#833). The version is the one the page showed; without it a customer's account
    # is refused (terms_required). Both are ignored on the team address.
    terms_version: str | None = Field(default=None, max_length=20)
    tips: bool | None = None  # left out means not agreed
    came_from: CameFromBody | None = None


class SigninBody(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=1024)


class TotpBody(BaseModel):
    email: str = Field(max_length=254)
    challenge: str = Field(max_length=4096)
    code: str = Field(max_length=16)


def _email(raw: str) -> str:
    """Shape only: a malformed address is 422 (that reveals nothing, §5.1)."""
    email = signup.normalise(raw)
    local, _, domain = email.partition("@")
    if not local or "." not in domain or " " in email or email.count("@") != 1:
        raise Invalid("email_invalid", "enter a valid email address", field="email")
    return email


def _client_ip(request: Request) -> str:
    # API Gateway's sourceIp, through Mangum. The API is not behind CloudFront (D-094); if a proxy is ever put
    # in front of it, this becomes the proxy's address and every per-IP bucket is shared by all users.
    return request.client.host if request.client else "-"


class CodeSent(BaseModel):
    status: Literal["code_sent"] = "code_sent"
    code_ttl_minutes: int  # auth.code_ttl_minutes, for the screen's copy
    code_max_tries: int  # auth.code_max_tries


class ResetVerifyBody(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=16)
    new_password: str = Field(max_length=1024)


class PasswordSetOut(BaseModel):
    status: Literal["password_set"] = "password_set"


class UserOut(BaseModel):
    id: str
    email: str
    is_support: bool = False  # the SPA lands support staff on /support, not onboarding (LLD-2 §6.2)


class SignedUpOut(BaseModel):
    access_token: str
    expires_in: int
    user: UserOut


class MembershipOut(BaseModel):
    business_id: str
    display_name: str
    gstin: str | None
    role: str


class SignedInOut(SignedUpOut):
    memberships: list[MembershipOut]


class TotpStepOut(BaseModel):
    step: Literal["totp"] = "totp"
    challenge: str  # the provider's opaque session string (L1-7); send it back with the code


class SessionActiveOut(BaseModel):
    """The sign-in was right but this user already has a live session. Nothing is open yet: ask the person, then call
    POST /auth/session/replace (yes) or /auth/session/cancel (no) with this token as the Bearer."""

    step: Literal["session_active"] = "session_active"
    access_token: str
    expires_in: int


class AccessTokenOut(BaseModel):
    access_token: str
    expires_in: int


class ErrorDetail(BaseModel):
    code: str
    message: str
    field: str | None = None
    fix: str | None = None
    unmet: list[str] | None = None  # password_weak only: the ids of the password rules not met


class ErrorOut(BaseModel):
    error: ErrorDetail
    challenge: str | None = None  # only on totp_not_accepted: the challenge to retry with


# Set here rather than taken from http.HTTPStatus, whose 422 phrase differs between
# Python 3.12 and 3.13, so openapi.json comes out the same on both.
_ERROR_DESCRIPTIONS = {
    400: "Bad Request",
    403: "This account can't do this",
    401: "Unauthorized",
    404: "Not Found",
    409: "Conflict",
    422: "Unprocessable Content",
    429: "Too Many Requests",
}


def error_responses(*statuses: int) -> dict:
    return {status: {"model": ErrorOut, "description": _ERROR_DESCRIPTIONS[status]} for status in statuses}


class PasswordRuleOut(BaseModel):
    id: str  # length, upper, lower, digit or special: the ids `unmet` in a password_weak error uses
    label: str


class PasswordPolicyOut(BaseModel):
    min_length: int
    max_length: int
    specials: str  # the special characters that count
    rules: list[PasswordRuleOut]  # in the order to show them


@router.get("/password-policy", response_model=PasswordPolicyOut)
def password_policy(clock: Annotated[Clock, Depends(get_clock)], request: Request, response: Response):
    """The password rules in force, from refdata, so the screens never carry their own copy. Public: it is the same
    for everyone and a person choosing a password is not signed in yet. Cached for a minute in the process and by the
    browser, so it cannot be used to make the database work."""
    response.headers["Cache-Control"] = f"public, max-age={passwords.POLICY_CACHE_SECONDS}"
    policy = passwords.cached_policy(clock.today(), request_id(request))
    return PasswordPolicyOut(
        min_length=policy.min_length, max_length=policy.max_length, specials=policy.specials,
        rules=[PasswordRuleOut(id=i, label=label) for i, label in policy.rules()])


@router.post("/visit", status_code=204, response_class=Response)
async def visit(request: Request, clock: Annotated[Clock, Depends(get_clock)]):
    """One visit to a public page, for the team's visit counts (service/visits.py). Public and cookie-free: the pages
    send it with `credentials: "omit"` as text/plain JSON (no CORS preflight), and the answer is always 204, whatever
    was sent, so it tells a caller nothing. Body: {"page": "/signup", "referrer": "https://www.google.com/"}."""
    raw = (await request.body())[:2048]
    try:
        body = json.loads(raw) if raw else {}
    except ValueError:
        body = {}
    if isinstance(body, dict):
        page, ref = body.get("page"), body.get("referrer")
        await run_in_threadpool(
            visits.count,
            page if isinstance(page, str) else None,
            ref if isinstance(ref, str) else None,
            request.headers.get("user-agent"),
            _client_ip(request),
            clock.today(),
            request_id(request),
        )
    return Response(status_code=204)


@router.post("/signup", status_code=202, response_model=CodeSent, responses=error_responses(422, 429))
def signup_request(
    body: SignupBody,
    request: Request,
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    terms = signup.request_code(
        _email(body.email), body.password, _client_ip(request), request_id(request), mail, clock.today(),
        staff=is_team(request),
    )
    return CodeSent(code_ttl_minutes=terms.ttl_minutes, code_max_tries=terms.max_tries)


@router.post("/signup/verify", response_model=SignedUpOut, responses=error_responses(400, 401, 422, 429))
def signup_verify(
    body: VerifyBody,
    request: Request,
    response: Response,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    site = site_of(request)
    came = body.came_from
    done = signup.verify(
        _email(body.email), body.code, body.password, _client_ip(request), request_id(request), idp, clock.today(),
        staff=site.staff, terms_version=body.terms_version, tips=body.tips is True,
        came_from=None if came is None else came_from.clean(came.source, came.medium, came.campaign, came.referrer, came.start),
    )
    _set_cookie(response, site, done.refresh_token)
    return {
        "access_token": done.access_token,
        "expires_in": done.expires_in,
        "user": {"id": str(done.user_id), "email": done.email},
    }


@router.post("/reset", status_code=202, response_model=CodeSent, responses=error_responses(422, 429))
def reset_request(
    body: EmailBody,
    request: Request,
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """§5.8: the same reply whether or not the email has an account."""
    terms = reset.request_reset(_email(body.email), _client_ip(request), request_id(request), mail, clock.today())
    return CodeSent(code_ttl_minutes=terms.ttl_minutes, code_max_tries=terms.max_tries)


@router.post("/reset/verify", response_model=PasswordSetOut, responses=error_responses(400, 422, 429))
def reset_verify(
    body: ResetVerifyBody,
    request: Request,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """§5.8. Sets no cookie: every session ends, and the user signs in again."""
    reset.verify_reset(
        _email(body.email),
        body.code,
        body.new_password,
        _client_ip(request),
        request_id(request),
        idp,
        mail,
        clock.today(),
    )
    return PasswordSetOut()


@router.post("/signin", response_model=SignedInOut | TotpStepOut | SessionActiveOut, responses=error_responses(401, 422, 429))
def signin_password(
    body: SigninBody,
    request: Request,
    response: Response,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    site = site_of(request)
    done = signin.sign_in(
        _email(body.email), body.password, _client_ip(request), request_id(request), idp, clock.today(), staff=site.staff
    )
    if isinstance(done, signin.TotpStep):
        demo_hint.print_two_step_code(idp, mail, email=_email(body.email))  # local demo only; a no-op anywhere else
        return TotpStepOut(challenge=done.challenge)
    return _signed_in(response, site, done)


@router.post("/signin/totp", response_model=SignedInOut | SessionActiveOut, responses=error_responses(401, 422, 429))
def signin_totp(
    body: TotpBody,
    request: Request,
    response: Response,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    site = site_of(request)
    done = signin.sign_in_totp(
        _email(body.email), body.challenge, body.code, _client_ip(request), request_id(request), idp, clock.today(),
        staff=site.staff,
    )
    return _signed_in(response, site, done)


def _signed_in(response: Response, site: Site, done: signin.SignedIn | signin.SessionActive) -> SignedInOut | SessionActiveOut:
    _set_cookie(response, site, done.refresh_token)
    if isinstance(done, signin.SessionActive):
        return SessionActiveOut(access_token=done.access_token, expires_in=done.expires_in)
    return SignedInOut(
        access_token=done.access_token,
        expires_in=done.expires_in,
        user=UserOut(id=str(done.user_id), email=done.email, is_support=done.is_support),
        memberships=[
            MembershipOut(business_id=str(m.business_id), display_name=m.display_name, gstin=m.gstin, role=m.role)
            for m in done.memberships
        ],
    )


def _bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    return auth[7:] if auth.lower().startswith("bearer ") else None


@router.post("/session/replace", response_model=SignedInOut, responses=error_responses(401, 429))
def session_replace(
    request: Request,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """Yes to "One session is already active. Sign out there and continue here?": ends the other session and opens
    this one. The Bearer is the access token /signin answered with (step "session_active")."""
    try:
        site = site_of(request)
        done = replace.replace(_bearer(request), _client_ip(request), request_id(request), idp, clock, staff=site.staff)
    except Deny as e:
        failed = deny_response(request, e)
        clear_refresh_cookie(failed, cookie_site(request))
        return failed
    return SignedInOut(
        access_token=done.access_token,
        expires_in=done.expires_in,
        user=UserOut(id=str(done.user_id), email=done.email, is_support=done.is_support),
        memberships=[
            MembershipOut(business_id=str(m.business_id), display_name=m.display_name, gstin=m.gstin, role=m.role)
            for m in done.memberships
        ],
    )


@router.post("/session/cancel", status_code=204)
def session_cancel(
    request: Request,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """No: the new sign-in does not complete and the other session keeps running. Always 204."""
    try:
        site = site_of(request)
    except Deny:
        pass  # nothing to protect: the answer is the same, and the cookie is cleared either way
    else:
        replace.cancel(_bearer(request), request.cookies.get(site.cookie), request_id(request), idp, clock)
    done = Response(status_code=204)
    clear_refresh_cookie(done, cookie_site(request))
    return done


def _set_cookie(response: Response, site: Site, refresh_token: str) -> None:
    response.set_cookie(
        site.cookie,
        refresh_token,
        max_age=COOKIE_MAX_AGE,
        path=COOKIE_PATH,
        secure=True,
        httponly=True,
        samesite="strict",
    )


def cookie_site(request: Request) -> Site:
    """Whose cookie to read or clear where any origin is let through: the team's only for the team's own origin."""
    return TEAM if is_team(request) else APP


def clear_refresh_cookie(response: Response, site: Site = APP) -> None:
    response.delete_cookie(site.cookie, path=COOKIE_PATH, secure=True, httponly=True, samesite="strict")


@router.post("/refresh", response_model=AccessTokenOut, responses=error_responses(401, 429))
def refresh(
    request: Request,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    clock: Annotated[Clock, Depends(get_clock)],
    via: Annotated[str | None, Query(max_length=20)] = None,
):
    """`via` says how the web app is running, for the monthly usage counts (#808); the device group is read from the
    User-Agent, which is not stored. An unknown `via` counts as a browser rather than failing the refresh."""
    try:
        site = site_of(request)
        tokens = sessions.refresh(
            request.cookies.get(site.cookie),
            _client_ip(request),
            request_id(request),
            idp,
            clock.today(),
            background=request.headers.get("x-background") == "1",
            staff=site.staff,
            usage=None if site.staff else usage.groups(via, request.headers.get("user-agent")),  # customers only
        )
    except Deny as e:
        failed = deny_response(request, e)
        clear_refresh_cookie(failed, cookie_site(request))
        return failed
    # The refresh token isn't rotated (L1-5), so the cookie is left as it is.
    return AccessTokenOut(access_token=tokens.access_token, expires_in=tokens.expires_in)


@router.post("/signout", status_code=204)
def signout(request: Request, idp: Annotated[AuthProvider, Depends(auth_provider)]):
    auth = request.headers.get("authorization", "")
    bearer = auth[7:] if auth.lower().startswith("bearer ") else None
    sessions.sign_out(bearer, request.cookies.get(cookie_site(request).cookie), request_id(request), idp)
    done = Response(status_code=204)
    clear_refresh_cookie(done, cookie_site(request))
    return done
