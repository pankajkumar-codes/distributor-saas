"""Units of work: one transaction, with the caller's context set for row-level security
(LLD-0 §3.1). This replaces #9's `bind_tenant`.

A business route gets its unit of work from the `business_uow` dependency:

    @router.get("/b/{business_id}/products")
    def products(uow: BusinessUoW): ...

`business_uow` parses the business ID (malformed is `Deny("not_found")`), opens the
transaction with the caller's `app.user_sub`, asks the principal resolver for the
caller's active membership, and only then sets `app.tenant_id` and `app.role`. Identity
registers the resolver at start-up (`set_principal_resolver`), so platform_common never
imports a module. The resolver raises `Deny` for anything that isn't an active
membership: not a member, a deactivated one, an unknown business.

The transaction commits once, after the endpoint returns and before the response is
sent (`scope="function"`), and rolls back on any exception. Every `app.*` setting is
transaction-local, so nothing leaks into the next request on the same connection.

A support user under a grant takes two steps (LLD-0 §3.1 [L0v3-2], LLD-2 §6.2): a short
read-write transaction records the `support.view` row and commits, then the request runs
in a read-only one that resolves the caller again, so a grant revoked in between is
refused and the view stays recorded even if the read fails. Between the two, a route the
owner did not share is refused (`support_access`), with the attempt recorded as refused.
"""

import logging
import sys
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from typing import Annotated

from fastapi import Depends, Request
from starlette.concurrency import run_in_threadpool
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from .auth import Caller, current_caller
from .errors import Deny, request_id
from .support_access import may_read

log = logging.getLogger("platform_common.uow")


@dataclass(frozen=True)
class Principal:
    """Who is calling, after the resolver checked them."""

    user_sub: str | None  # Cognito sub; the grandfathered identity policies read app.user_sub
    request_id: str
    user_id: uuid.UUID | None = None  # identity.users.id, from LLD-1 on
    session_id: uuid.UUID | None = None  # None for jobs and the retention role
    business_id: uuid.UUID | None = None
    role: str | None = None  # owner | admin | billing | ca
    support_grant_id: uuid.UUID | None = None
    support_sections: frozenset[str] = frozenset()  # what the grant covers (support_access.SECTIONS); empty for a member
    # The business is closing (issue #699): its owner may read, download and undo; nothing else is written.
    closing: bool = False


# (tx, caller, business_id or None, request_id) -> Principal, or raise Deny.
PrincipalResolver = Callable[[Session, Caller, uuid.UUID | None, str], Principal]

_resolver: PrincipalResolver | None = None
_factory: sessionmaker | None = None
_open: ContextVar[bool] = ContextVar("platform_common.uow_open", default=False)


def set_principal_resolver(resolver: PrincipalResolver | None) -> None:
    global _resolver
    _resolver = resolver


def set_session_factory(factory: sessionmaker | None) -> None:
    """Tests and local tools point units of work at another database; None restores the default."""
    global _factory
    _factory = factory


def _session_factory() -> sessionmaker:
    global _factory
    if _factory is None:
        from .db import session_factory

        _factory = session_factory()
    return _factory


_side_factory: sessionmaker | None = None


def set_side_session_factory(factory: sessionmaker | None) -> None:
    """Tests point the side connection at their database; None restores the default."""
    global _side_factory
    _side_factory = factory


def side_session_factory() -> sessionmaker:
    """A second connection, for a short transaction that must commit while a unit of work is still open (#728: a spend
    reservation made before a paid call). The unit of work's own pool has one connection on Lambda, so this one comes
    from a separate engine, opened only when first used. Keep these transactions short and never touch a row the open
    unit of work has locked: the two connections would wait on each other."""
    global _side_factory
    if _side_factory is None:
        from .db import side_session_factory as made

        _side_factory = made()
    return _side_factory


def is_open() -> bool:
    """True inside a unit of work. Code that opens its own transaction (rate.hit) checks it."""
    return _open.get()


def session_factory() -> sessionmaker:
    """The factory units of work use, for code that must commit on its own first (rate.hit)."""
    return _session_factory()


_SET_CONTEXT = text(
    "select set_config('app.user_id', :user_id, true), set_config('app.user_sub', :user_sub, true),"
    " set_config('app.tenant_id', :tenant_id, true), set_config('app.role', :role, true),"
    " set_config('app.support_grant_id', :grant, true), set_config('app.request_id', :request_id, true)"
)


def _set_context(tx: Session, p: Principal) -> None:
    def s(value) -> str:
        return "" if value is None else str(value)

    tx.execute(
        _SET_CONTEXT,
        {
            "user_id": s(p.user_id),
            "user_sub": s(p.user_sub),
            "tenant_id": s(p.business_id),
            "role": s(p.role),
            "grant": s(p.support_grant_id),
            "request_id": p.request_id,
        },
    )


class UnitOfWork:
    def __init__(self, tx: Session, principal: Principal, read_only: bool):
        self.tx = tx
        self.principal = principal
        self.read_only = read_only
        # A support session was let in to this route by the sections its grant covers. `require` relies on it.
        self.support_admitted = False
        self._after_commit: list[Callable[[], None]] = []

    def after_commit(self, fn: Callable[[], None]) -> None:
        """Run `fn` only once the transaction has committed (SQS sends, mail)."""
        self._after_commit.append(fn)

    def become_user(self, user_id: uuid.UUID, user_sub: str) -> None:
        """Bind a public unit of work to the user it just created (sign-up), so the
        user-level audit row and later statements run as that user."""
        if self.principal.user_id is not None or self.principal.business_id is not None:
            raise RuntimeError("become_user is only for a public unit of work")
        self._bind(replace(self.principal, user_id=user_id, user_sub=user_sub))

    def enter_new_business(self, business_id: uuid.UUID) -> None:
        """Bind a /me unit of work to the business it is creating (LLD-1 §5.10), as its
        owner, so the business and membership inserts pass their policies and the
        business-level audit row names it. The membership insert itself is still checked
        by the database (identity.is_bootstrap_owner)."""
        p = self.principal
        if p.user_id is None or p.business_id is not None or p.support_grant_id is not None:
            raise RuntimeError("enter_new_business is only for a signed-in user's /me unit of work")
        self._bind(replace(p, business_id=business_id, role="owner"))

    def become_read_only(self) -> None:
        """Switch to app_ro for the rest of the transaction (L0-7). A unit of work resolves
        its caller as app_rw, because identity.auth_resolve is app_rw only; reads that
        policies allow only to app_ro (the /me business cards) come after this."""
        if not self.read_only:
            self.tx.execute(text("set local role app_ro"))
            self.read_only = True

    def _bind(self, principal: Principal) -> None:
        self.principal = principal
        _set_context(self.tx, principal)


@contextmanager
def _transaction(principal: Principal, read_only: bool) -> Iterator[UnitOfWork]:
    """The transaction itself: opens, sets `app.*`, commits at exit or rolls back on error. It does not touch
    the nesting flag or run after_commit callbacks; unit_of_work and the async dependencies do those."""
    with _session_factory()() as tx:
        with tx.begin():
            if read_only:
                # Must come before any other statement in the transaction.
                tx.execute(text("set transaction read only"))
                tx.execute(text("set local role app_ro"))
            uow = UnitOfWork(tx, principal, read_only)
            _set_context(tx, principal)
            yield uow


def _run_after_commit(uow: UnitOfWork, request_id_: str) -> None:
    for fn in uow._after_commit:
        try:
            fn()
        except Exception:
            # The commit stands; work that must happen goes through the outbox (§3.7).
            log.exception("after_commit callback failed", extra={"request_id": request_id_})


@contextmanager
def unit_of_work(principal: Principal, *, read_only: bool = False) -> Iterator[UnitOfWork]:
    """One transaction with `app.*` set from `principal`. Commits at exit, rolls back on error.

    `read_only` also makes the transaction read only and switches to `app_ro` (L0-7).
    Nesting raises: interface functions take `uow.tx` and never open or commit their own.
    """
    if _open.get():
        raise RuntimeError("unit_of_work is already open; pass uow.tx down instead")
    _open.set(True)
    try:
        with _transaction(principal, read_only) as uow:
            yield uow
    finally:
        _open.set(False)
    _run_after_commit(uow, principal.request_id)


@asynccontextmanager
async def _async_unit_of_work(principal: Principal, *, read_only: bool = False) -> AsyncIterator[UnitOfWork]:
    """The same unit of work for the async dependencies, with every database step (connect, the statements
    that set the context, commit or rollback, the after_commit callbacks) run in the threadpool, so a database
    that is slow or stuck holds one worker thread, not the event loop. Before this, one stuck statement
    stopped every request, health checks included.

    The nesting flag is set here, in the request's own context, which is the one the endpoint's context
    copy inherits (see the note above the dependencies); worker threads never set it.
    """
    if _open.get():
        raise RuntimeError("unit_of_work is already open; pass uow.tx down instead")
    _open.set(True)
    try:
        cm = _transaction(principal, read_only)
        uow = await run_in_threadpool(cm.__enter__)
        try:
            yield uow
        except BaseException:
            # Roll back off the loop as well. A transaction's __exit__ does not swallow the error: re-raised here.
            await run_in_threadpool(cm.__exit__, *sys.exc_info())
            raise
        else:
            await run_in_threadpool(cm.__exit__, None, None, None)
    finally:
        _open.set(False)
    await run_in_threadpool(_run_after_commit, uow, principal.request_id)


def parse_id(raw: str) -> uuid.UUID:
    """A path ID from the client. Malformed looks exactly like unknown."""
    try:
        return uuid.UUID(raw)
    except (ValueError, TypeError, AttributeError):
        raise Deny("not_found") from None


def _resolve(uow: UnitOfWork, caller: Caller, business_id: uuid.UUID | None) -> Principal:
    if _resolver is None:
        raise RuntimeError("no principal resolver registered; identity sets one at start-up")
    principal = _resolver(uow.tx, caller, business_id, uow.principal.request_id)
    if principal.business_id != business_id or principal.user_sub != caller.user_sub:
        raise RuntimeError("principal resolver returned a principal for another business or user")
    if principal.support_grant_id is not None and business_id is None:
        raise RuntimeError("principal resolver returned a support grant outside a business")
    return principal


def _route_template(request: Request) -> str | None:
    return getattr(request.scope.get("route"), "path", None)


def _record_support_view(uow: UnitOfWork, request: Request, admitted: bool) -> None:
    """Step 1: one `support.view` row in the business's log (NF-1). Method, route template,
    the object's ID and whether it was refused: never the query string or body."""
    from . import audit  # audit -> permissions -> uow

    business = str(uow.principal.business_id)
    object_id = None
    for name, value in request.path_params.items():
        if name == "business_id":
            continue
        try:
            object_id = uuid.UUID(str(value))
        except ValueError:
            continue
    if object_id is not None and str(object_id) == business:
        object_id = None  # the business itself is no object: target_id and data agree (Staff 2 (3), #59)
    data = {"method": request.method, "route_template": _route_template(request),
            "object_id": None if object_id is None else str(object_id)}
    if not admitted:
        data["refused"] = True
    audit.record(uow, "support.view", "route", object_id, data=data)


# The dependencies are async on purpose. FastAPI runs a sync dependency and a sync
# endpoint each in its own threadpool call with a copy of the request's context, so a
# nested-call flag set in a sync dependency is invisible to the endpoint. An async
# dependency runs in the request's own context, which the endpoint's copy inherits, so
# `unit_of_work` raises when a route tries to open a second one. Their database work
# runs in the threadpool (`_async_unit_of_work`), never on the event loop: only the flag
# is set on the loop.


def _bind_resolved(uow: UnitOfWork, caller: Caller, business_id: uuid.UUID | None) -> Principal:
    principal = _resolve(uow, caller, business_id)
    uow._bind(principal)
    return principal


def _read_only_step(uow: UnitOfWork, caller: Caller, business_id: uuid.UUID, first: Principal, request: Request) -> None:
    uow.tx.execute(text("set transaction read only"))
    again = _resolve(uow, caller, business_id)
    if again.support_grant_id != first.support_grant_id:
        raise Deny("support_no_grant")  # revoked, expired or replaced since step 1
    if not may_read(request.method, _route_template(request), again.support_sections):
        raise Deny("support_not_shared")  # the owner took this section back since step 1
    uow._bind(again)
    uow.become_read_only()
    uow.support_admitted = True


async def business_uow(business_id: str, request: Request) -> AsyncIterator[UnitOfWork]:
    """FastAPI dependency for every `/api/v1/b/{business_id}/...` route."""
    caller = current_caller(request)  # first: a caller who is not signed in gets 401 whatever the id looks like (#283)
    bid = parse_id(business_id)
    rid = request_id(request)
    async with _async_unit_of_work(Principal(user_sub=caller.user_sub, request_id=rid)) as uow:
        principal = await run_in_threadpool(_bind_resolved, uow, caller, bid)
        if principal.support_grant_id is None:
            yield uow
            return
        admitted = may_read(request.method, _route_template(request), principal.support_sections)
        await run_in_threadpool(_record_support_view, uow, request, admitted)
    if not admitted:
        raise Deny("support_not_shared")
    # Step 2. Read only from here on: Postgres refuses any write, definer functions
    # included, and the mode can't be turned back. The resolver still runs as app_rw
    # (identity.auth_resolve is app_rw only) and skips its session touch when read only.
    async with _async_unit_of_work(Principal(user_sub=caller.user_sub, request_id=rid)) as uow:
        await run_in_threadpool(_read_only_step, uow, caller, bid, principal, request)
        yield uow


@contextmanager
def me_read_uow(caller: Caller, request_id_: str) -> Iterator[UnitOfWork]:
    """`me_uow` for code that opens its units of work itself (the client view, D-135): the caller's session is
    checked with no business bound, then the transaction runs as `app_ro`, so the /me read policies apply and
    nothing can be written. Not read only at the start: the resolver touches the session first."""
    with unit_of_work(Principal(user_sub=caller.user_sub, request_id=request_id_)) as uow:
        _bind_resolved(uow, caller, None)
        uow.become_read_only()
        yield uow


@contextmanager
def member_read_uow(caller: Caller, business_id: uuid.UUID, request_id_: str) -> Iterator[UnitOfWork]:
    """A read-only unit of work bound to one business, for a /me route that reads several of the caller's
    businesses one after another (the client view, D-135). The same check as `business_uow`: the resolver
    confirms the session and an active membership of this business, and only then are `app.tenant_id` and
    `app.role` set, so row-level security limits every read to this one business. A support grant is not a
    membership and is refused here (`Deny("not_found")`). The resolver's session touch (`last_activity_at`, as on
    every /b route) is the one write; after the check the transaction turns read only and runs as `app_ro`, so
    nothing under it can write. Use one of these per business, never nested: each commits before the next opens."""
    with unit_of_work(Principal(user_sub=caller.user_sub, request_id=request_id_)) as uow:
        principal = _bind_resolved(uow, caller, business_id)
        if principal.support_grant_id is not None:  # _resolve already refuses another business
            raise Deny("not_found")
        uow.tx.execute(text("set transaction read only"))
        uow.become_read_only()
        yield uow


async def me_uow(request: Request) -> AsyncIterator[UnitOfWork]:
    """FastAPI dependency for `/api/v1/me/...`: the signed-in user, no business."""
    caller = current_caller(request)
    async with _async_unit_of_work(Principal(user_sub=caller.user_sub, request_id=request_id(request))) as uow:
        await run_in_threadpool(_bind_resolved, uow, caller, None)
        yield uow


async def public_uow(request: Request) -> AsyncIterator[UnitOfWork]:
    """FastAPI dependency for auth and share-link routes: no user, no business."""
    async with _async_unit_of_work(Principal(user_sub=None, request_id=request_id(request))) as uow:
        yield uow


BusinessUoW = Annotated[UnitOfWork, Depends(business_uow, scope="function")]
MeUoW = Annotated[UnitOfWork, Depends(me_uow, scope="function")]
PublicUoW = Annotated[UnitOfWork, Depends(public_uow, scope="function")]

