"""Refusals and errors, and the one response shape for them (LLD-0 §3.2).

`Deny` is every refusal that must not tell the caller whether the thing exists: not a
member, wrong role, unknown or malformed ID. All of them render as the same 404 body,
and only the log carries the reason. The one exception is `session_invalid`, which is
401 so the web app knows to refresh or sign in; it reveals nothing about any business.

`AppError` and its subclasses are errors the caller is meant to see and fix. Anything
else becomes a 500 with no exception text in the body.
"""

import logging
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

log = logging.getLogger("platform_common.errors")

DenyReason = Literal["not_member", "role_denied", "not_found", "support_no_grant", "support_not_shared", "session_invalid"]
DENY_REASONS: frozenset[str] = frozenset(DenyReason.__args__)


class Deny(Exception):
    def __init__(self, reason: DenyReason):
        if reason not in DENY_REASONS:
            raise ValueError(f"unknown deny reason {reason!r}")
        super().__init__(reason)
        self.reason = reason


class AppError(Exception):
    status = 400
    code = "bad_request"

    def __init__(self, code: str | None = None, message: str = "", *, field: str | None = None, fix: str | None = None,
                 errors: list[dict] | None = None):
        super().__init__(message or code or self.code)
        self.code = code or self.code
        self.message = message
        self.field = field
        self.fix = fix
        # Every field problem a form check found, the first of them also being code/message/field above, so a form
        # can show them all at once (#837). Absent when there is only one.
        self.errors = errors

    def item(self) -> dict:
        out = {"code": self.code, "message": self.message}
        if self.field:
            out["field"] = self.field
        if self.fix:
            out["fix"] = self.fix
        return out

    def body(self) -> dict:
        error = self.item()
        if self.errors and len(self.errors) > 1:
            error["errors"] = self.errors
        return {"error": error}


class Conflict(AppError):
    status = 409
    code = "conflict"


class Invalid(AppError):
    status = 422
    code = "invalid"


class Problems:
    """Collects the field problems of a whole form instead of stopping at the first (#837).

        found = Problems()
        name = found.check(checks.name, body.get("name"))
        ...
        found.raise_if_any()

    `check` returns the checked value, or None when it raised Invalid; raise_if_any raises the first Invalid with all
    of them in `errors`. Only Invalid is collected: any other error stops at once, as before."""

    def __init__(self) -> None:
        self.found: list[Invalid] = []

    def check(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Invalid as e:
            self.found.append(e)
            return None

    def add(self, e: "Invalid") -> None:
        self.found.append(e)

    def has(self, field_prefix: str) -> bool:
        return any((e.field or "").startswith(field_prefix) for e in self.found)

    def raise_if_any(self) -> None:
        if not self.found:
            return
        first = self.found[0]
        if len(self.found) > 1:
            first.errors = [e.item() for e in self.found]
        raise first


class Gone(AppError):
    """The thing existed but can't be used any more: an expired invitation or share link."""

    status = 410
    code = "gone"


class RateLimited(AppError):
    status = 429
    code = "rate_limited"

    def __init__(self, retry_after: int, message: str = "too many requests"):
        super().__init__(message=message)
        self.retry_after = retry_after


NOT_FOUND_BODY = {"error": {"code": "not_found", "message": "not found"}}
SESSION_BODY = {"error": {"code": "session_invalid", "message": "sign in again"}}


MAX_REQUEST_ID = 64


def request_id(request: Request) -> str:
    """API Gateway's request ID in AWS; otherwise the client's X-Request-ID, capped, since it
    goes into app.request_id and the logs."""
    event = request.scope.get("aws.event") or {}
    rid = event.get("requestContext", {}).get("requestId") or request.headers.get("x-request-id") or "-"
    return rid[:MAX_REQUEST_ID]


def _route(request: Request) -> str:
    route = request.scope.get("route")
    return getattr(route, "path", None) or request.url.path


def deny_response(request: Request, exc: Deny) -> JSONResponse:
    log.info(
        "deny",
        extra={"event": "deny", "reason": exc.reason, "request_id": request_id(request), "route": _route(request)},
    )
    if exc.reason == "session_invalid":
        return JSONResponse(SESSION_BODY, status_code=401)
    return JSONResponse(NOT_FOUND_BODY, status_code=404)


def app_error_response(request: Request, exc: AppError) -> JSONResponse:  # noqa: ARG001
    headers = {"Retry-After": str(exc.retry_after)} if isinstance(exc, RateLimited) else None
    return JSONResponse(exc.body(), status_code=exc.status, headers=headers)


def validation_response(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's own 422 in the platform shape, naming the first bad field.

    A path parameter that doesn't parse is a malformed ID, which is the same 404 as an
    unknown one (ON-2), so it can't be used to tell the two apart.
    """
    first = exc.errors()[0] if exc.errors() else {}
    loc = [str(part) for part in first.get("loc", ())]
    if loc[:1] == ["path"]:
        return deny_response(request, Deny("not_found"))
    field = ".".join(loc[1:]) or None
    # Every bad field, so a form can show them all at once (#837); the first is also the error itself.
    errors = []
    for e in exc.errors():
        where = [str(part) for part in e.get("loc", ())]
        if where[:1] != ["path"]:
            errors.append(Invalid("invalid", e.get("msg", "invalid request"), field=".".join(where[1:]) or None).item())
    return app_error_response(request, Invalid("invalid", first.get("msg", "invalid request"), field=field,
                                               errors=errors))


def internal_error_response(request: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled error", exc_info=exc, extra={"request_id": request_id(request), "route": _route(request)})
    return JSONResponse({"error": {"code": "internal", "message": "something went wrong"}}, status_code=500)


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(Deny, deny_response)
    app.add_exception_handler(AppError, app_error_response)
    app.add_exception_handler(RequestValidationError, validation_response)
    app.add_exception_handler(Exception, internal_error_response)
