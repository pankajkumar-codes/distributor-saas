"""The API Lambda: every module's router, mounted under /api/v1."""

import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from mangum import Mangum
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware

from app import runtime
from app.account.api import router as account_router
from app.home.api import router as home_router
from app.workspace.api import router as workspace_router
from app.modules.business.api import router as business_router
from app.modules.business.api_lookup import router as gstin_lookup_router
from app.modules.catalog.api_customers import router as customers_router
from app.modules.catalog.api_imports import router as product_imports_router
from app.modules.catalog.api_products import router as products_router
from app.modules.catalog.api_stock import router as stock_router
from app.modules.imports.api import router as uploads_router
from app.modules.imports.api_purchases import router as purchases_router
from app.modules.imports.api_own_ai import router as own_ai_router
from app.modules.imports.api_preview import router as preview_router
from app.modules.imports.api_gstr2b import router as gstr2b_router
from app.modules.imports.api_payouts import router as payouts_router
from app.modules.imports.readers import register_readers
from app.modules.sales.api import router as drafts_router
from app.modules.sales.api_payments import router as payments_router
from app.modules.identity.api import router as identity_router
from app.modules.identity.api_auth import router as auth_router
from app.modules.identity.api_me import router as me_router
from app.modules.identity.api_grants import router as grants_router
from app.modules.identity.api_staff import router as staff_router
from app.modules.identity.api_staff_metrics import router as staff_metrics_router
from app.modules.identity.api_support import router as support_router
from app.modules.identity.api_support_requests import router as support_requests_router
from app.modules.identity.api_team import router as team_router
from app.modules.identity.interface import resolve_principal
from app.modules.identity.providers import auth_provider
from app.modules.filing.api import router as filing_router
from app.modules.filing.api_annual import router as annual_router
from app.modules.filing.api_period_files import router as period_files_router
from app.modules.filing.api_period_gate import router as period_gate_router
from app.modules.filing.api_table13 import router as table13_router
from app.modules.filing.api_worksheet import router as worksheet_router
from app.modules.refdata.api import router as refdata_router
from app.ratelimits import throttle
from platform_common import db
from platform_common.auth import debug_env, on_lambda
from platform_common.errors import install_error_handlers
from platform_common.jobs_api import router as jobs_router
from platform_common.bodylimit import BodyLimit
from platform_common.textcheck import RejectNul
from platform_common.uow import set_principal_resolver

API_PREFIX = "/api/v1"
# Per-user, per-business limits on writes and heavy reads (app/ratelimits.py, #472). Added to every router, so a
# route only needs a line in ratelimits.LIMITS; a route not listed there costs nothing.
THROTTLE = [Depends(throttle)]

# Set on every response by the app itself, so they hold on the API Gateway endpoint (the API is not behind
# CloudFront, D-094) and locally. An answer that already carries one keeps it. HSTS is harmless over plain
# http (browsers ignore it there). The API returns JSON and files, never a page, so the CSP forbids everything.
SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"strict-transport-security", b"max-age=31536000"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"no-referrer"),
)
API_CSP = (b"content-security-policy", b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'")


class SecurityHeaders:
    """Pure ASGI middleware: add the headers above to every HTTP response, even an error or a 404."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        csp = scope.get("path", "").startswith(API_PREFIX)  # the dev-only /docs page needs its own scripts

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                have = {name.lower() for name, _ in headers}
                for pair in (*SECURITY_HEADERS, *((API_CSP,) if csp else ())):
                    if pair[0] not in have:
                        headers.append(pair)
                message = {**message, "headers": headers}
            await send(message)

        await self.inner(scope, receive, send_with_headers)


# How many API requests one server process works on at once; the rest wait their turn (#491). Each request holds at
# most one database connection at a time and runs its database steps in the threadpool (platform_common.uow), so
# with more requests in flight than the connection pool holds (SQLAlchemy's default 5 + 10 overflow), requests that
# hold a connection wait for a free thread while every thread waits for a connection: the process stops answering
# until the pool's 30 second timeout fails them all. Waiting here, on the event loop, costs no thread and no
# connection. On Lambda each instance takes one request at a time, so the limit never binds there.
MAX_IN_FLIGHT = 15


class InFlightLimit:
    """Pure ASGI middleware: at most MAX_IN_FLIGHT /api/v1 requests at once in this process; /health never waits."""

    def __init__(self, inner, limit: int = MAX_IN_FLIGHT):
        self.inner = inner
        self.limit = limit
        self._sem: asyncio.Semaphore | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

    def _semaphore(self) -> asyncio.Semaphore:
        # One per event loop: a semaphore made on one loop can't be awaited on another (tests, Mangum).
        loop = asyncio.get_running_loop()
        if self._sem is None or self._loop is not loop:
            self._sem, self._loop = asyncio.Semaphore(self.limit), loop
        return self._sem

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if scope["type"] != "http" or not path.startswith(API_PREFIX) or path == f"{API_PREFIX}/health":
            return await self.inner(scope, receive, send)
        async with self._semaphore():
            await self.inner(scope, receive, send)


# Production-ready item 7: API Gateway HTTP APIs never compress, so the app does. Answers under 1 KB stay as they
# are (gzip plus Lambda's base64 would make them bigger). Level 6 is gzip's own default: close to 9 in size for
# much less CPU. PDFs, ZIPs and pictures are already compressed and are passed through.
COMPRESS_MIN_BYTES = 1024
COMPRESS_LEVEL = 6
_ALREADY_COMPRESSED = (*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/pdf")
_NEVER_COMPRESS = (f"{API_PREFIX}/auth/", f"{API_PREFIX}/me/totp/")


class CompressAnswers:
    """Pure ASGI middleware: gzip /api/v1 answers over COMPRESS_MIN_BYTES when the caller accepts gzip.

    Answers that carry a secret are never compressed: the sign-in routes (tokens) and two-step setup (the TOTP
    secret). A compressed secret next to text the caller chose is what the BREACH attack measures."""

    def __init__(self, inner):
        self.inner = inner
        self.gzip = GZipMiddleware(
            inner,
            minimum_size=COMPRESS_MIN_BYTES,
            compresslevel=COMPRESS_LEVEL,
            exclude_content_types=_ALREADY_COMPRESSED,
        )

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if not path.startswith(API_PREFIX) or path.startswith(_NEVER_COMPRESS):
            return await self.inner(scope, receive, send)
        await self.gzip(scope, receive, send)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Local only (uvicorn): build the fake IdP now, so its keys verify bearer tokens from
    # the first request, not only after some /auth call has built it. Lambda runs with
    # lifespan off and has no fake IdP.
    if debug_env():
        auth_provider()
    yield


app = FastAPI(title="gst-app", root_path_in_servers=False, lifespan=lifespan)
app.add_middleware(RejectNul)  # no NUL character in any query string or JSON body (#281)
app.add_middleware(BodyLimit)  # added last, so it runs first: no body over 1 MB is read or parsed (#739)
install_error_handlers(app)  # Deny -> 404, AppError -> its status, anything else -> 500 (LLD-0 §3.2)
app.include_router(identity_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(auth_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(me_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(staff_router, prefix=API_PREFIX, dependencies=THROTTLE)  # the company's own area (D-187)
app.include_router(staff_metrics_router, prefix=API_PREFIX, dependencies=THROTTLE)  # team metrics dashboards (D-196)
app.include_router(support_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(support_requests_router, prefix=API_PREFIX, dependencies=THROTTLE)  # issue #812
app.include_router(grants_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(team_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(business_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(gstin_lookup_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(home_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(workspace_router, prefix=API_PREFIX, dependencies=THROTTLE)  # /me/clients (D-135), off by default
app.include_router(account_router, prefix=API_PREFIX, dependencies=THROTTLE)  # data export (#699), off by default
app.include_router(product_imports_router, prefix=API_PREFIX, dependencies=THROTTLE)  # before products: /products/import-template
app.include_router(products_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(stock_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(customers_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(drafts_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(payments_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(filing_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(worksheet_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(annual_router, prefix=API_PREFIX, dependencies=THROTTLE)  # GSTR-9 preparation (#706), off by default
app.include_router(period_files_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(period_gate_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(table13_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(uploads_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(purchases_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(own_ai_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(preview_router, prefix=API_PREFIX, dependencies=THROTTLE)  # look at an uploaded file (#950)
app.include_router(gstr2b_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(payouts_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(refdata_router, prefix=API_PREFIX, dependencies=THROTTLE)
app.include_router(jobs_router, prefix=API_PREFIX, dependencies=THROTTLE)  # platform routes (LLD-0 §3.7)
if debug_env():
    from app.dev_routes import router as dev_router

    app.include_router(dev_router, prefix=API_PREFIX, dependencies=THROTTLE)

    from app.demo_readers import register_demo_readers

    register_demo_readers()  # only when DEMO_READERS=1: the local demo's invented layout
# business_uow and me_uow check every caller through identity (LLD-1 §6).
set_principal_resolver(resolve_principal)
register_readers()  # Amazon, Flipkart, Meesho (R1-M4) and the own-invoice template (R1-M5)
runtime.configure()  # the jobs queue and object store for this environment


@app.get(f"{API_PREFIX}/health")
async def health():  # async: answered on the event loop, so it never waits for a busy or stuck worker thread
    return {"status": "ok"}


# The handlers take these two headers as optional so a missing one gets the API's own error
# (for example idempotency_key_required) instead of a generic 422. They are
# mandatory for callers, so the contract says required (#282).
_REQUIRED_HEADERS = {"Idempotency-Key", "If-Match"}
# Genuinely optional today: the first band for a year takes no If-Match, and a purchase draft's
# confirm and discard work without a key (a key only makes a retry safe).
_STAYS_OPTIONAL = {
    ("put", "/api/v1/b/{business_id}/turnover-bands/{fy}", "If-Match"),
    ("post", "/api/v1/b/{business_id}/purchase-drafts/{draft_id}/confirm", "Idempotency-Key"),
    ("post", "/api/v1/b/{business_id}/purchase-drafts/{draft_id}/discard", "Idempotency-Key"),
    ("post", "/api/v1/b/{business_id}/own-ai-drafts/{draft_id}/confirm", "Idempotency-Key"),  # #732, as purchases
    ("post", "/api/v1/b/{business_id}/own-ai-drafts/{draft_id}/set-aside", "Idempotency-Key"),
}


def _openapi_with_required_headers() -> dict:
    if app.openapi_schema:
        return app.openapi_schema
    schema = FastAPI.openapi(app)
    canonical = {h.lower(): h for h in _REQUIRED_HEADERS}
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            for parameter in operation.get("parameters", []):
                # A handler declared as `idempotency_key: str | None = Header(None)` is named in
                # lowercase in the schema, so the match ignores case.
                name = canonical.get(parameter["name"].lower())
                if parameter.get("in") == "header" and name:
                    parameter["required"] = (method, path, name) not in _STAYS_OPTIONAL
    return schema


app.openapi = _openapi_with_required_headers  # type: ignore[method-assign]


# The whole app is wrapped, not added with add_middleware: Starlette answers an unhandled exception (the 500) in
# a layer outside every added middleware, which would leave that response without the headers. Lambda and
# uvicorn run `asgi`; `app` stays for the OpenAPI export and the tests of single routes.
asgi = SecurityHeaders(CompressAnswers(InFlightLimit(app)))
handler = Mangum(asgi, lifespan="off")


# A health check as API Gateway sends it (HTTP API, payload 2.0).
_WARM_UP_EVENT = {
    "version": "2.0",
    "routeKey": f"GET {API_PREFIX}/health",
    "rawPath": f"{API_PREFIX}/health",
    "rawQueryString": "",
    "headers": {"host": "warm-up"},
    "requestContext": {
        "http": {"method": "GET", "path": f"{API_PREFIX}/health", "protocol": "HTTP/1.1", "sourceIp": "127.0.0.1"},
        "stage": "$default",
    },
    "isBase64Encoded": False,
}


def warm_up() -> None:
    """On Lambda, do the one-time work of a first request while the instance starts, not while a person waits: FastAPI
    prepares its routes on the first request it matches, and the database engine loads its AWS client. No connection is
    opened. A failure here is logged and left for the first real request to report, so it never stops a start."""
    if not on_lambda():
        return
    try:
        handler(_WARM_UP_EVENT, None)
        db.engine()
    except Exception:
        logging.getLogger(__name__).exception("warm-up failed; the first request will do this work instead")


warm_up()
