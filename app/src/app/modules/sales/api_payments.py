"""Payments received, money owed and the UPI and bank settings (#599, #990, docs/PAYMENTS.md), under /api/v1/b/{business_id}.

Every route but GET /payments/settings answers 404 while refdata `payments.enabled` is off (D-137); that one says
`enabled: false` so the web knows to hide the screens. Money is a 2-place decimal string both ways: a JSON number is
refused by the type, so a float never reaches the service. Recording and removing take an Idempotency-Key.
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Path, Query, Request
from fastapi import status as http
from pydantic import BaseModel, ConfigDict, Field

from platform_common.clock import Clock, get_clock
from platform_common.errors import Deny
from platform_common.idempotency import run_once
from platform_common.paging import MAX_LIMIT, MAX_OFFSET
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, parse_id

from . import bank_accounts, payments

router = APIRouter(tags=["payments"])

VIEW = [Depends(require(Permission.DOCUMENTS_VIEW))]
MARK_PAID = [Depends(require(Permission.DOCUMENTS_MARK_PAID))]
SETTINGS = [Depends(require(Permission.SETTINGS_EDIT))]
Today = Annotated[Clock, Depends(get_clock)]


def _m(x: Decimal) -> str:
    return str(Decimal(x).quantize(payments.CENT))


def _on(uow: BusinessUoW, clock: Clock) -> None:
    if not payments.enabled(uow.tx, clock.today()):
        raise Deny("not_found")


# --- settings --------------------------------------------------------------------------------------------------------


AccountType = Literal["current", "savings", "cash_credit", "overdraft"]
Position = Annotated[int, Path(ge=1, le=bank_accounts.MAX_ACCOUNTS)]


class BankAccountOut(BaseModel):
    position: int  # its place on the invoice, from 1
    account_name: str
    account_number: str  # only its last characters for our support team
    ifsc: str
    bank_name: str
    branch: str | None = None
    account_type: AccountType | None = None
    version: int


class BankAccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_name: Annotated[str, Field(max_length=100)]
    account_number: Annotated[str, Field(max_length=60)]  # spaces and hyphens are dropped
    ifsc: Annotated[str, Field(max_length=20)]
    bank_name: Annotated[str, Field(max_length=100)]
    branch: Annotated[str, Field(max_length=100)] | None = None
    account_type: AccountType | None = None
    version: Annotated[int, Field(ge=0)]  # 0 when none was saved


class PaymentSettingsOut(BaseModel):
    enabled: bool  # the switch payments.enabled; while false nothing else is sent and the web shows nothing new
    upi_id: str | None = None
    upi_name: str | None = None
    version: int | None = None  # 0 before the first save; send it back on PUT
    bank_accounts: list[BankAccountOut] | None = None  # printed on new invoices; at most one for now


class PaymentSettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    upi_id: Annotated[str, Field(max_length=256)] | None = None  # empty or null: no QR on new invoices
    upi_name: Annotated[str, Field(max_length=100)] | None = None
    version: Annotated[int, Field(ge=0)]


def _settings(uow: BusinessUoW) -> dict:
    return {"enabled": True, **payments.get_settings(uow.tx, uow.principal.business_id),
            "bank_accounts": bank_accounts.shown(uow)}


@router.get("/b/{business_id}/payments/settings", response_model=PaymentSettingsOut, dependencies=VIEW)
def get_payment_settings(uow: BusinessUoW, clock: Today):
    """Whether payments are switched on, and the UPI ID and bank details printed on new invoices. Never a 404: while
    the switch is off it answers `enabled: false` with the other fields null."""
    uow.become_read_only()
    if not payments.enabled(uow.tx, clock.today()):
        return {"enabled": False}
    return _settings(uow)


@router.put("/b/{business_id}/payments/settings", response_model=PaymentSettingsOut, dependencies=SETTINGS)
def put_payment_settings(body: PaymentSettingsIn, uow: BusinessUoW, clock: Today):
    """Saves the UPI ID and payee name (owner and admin). Invoices issued from now on carry them and print a QR;
    invoices already issued never change. `version` must be the one read (stale_record otherwise)."""
    _on(uow, clock)
    payments.put_settings(uow, body.model_dump())
    return _settings(uow)


@router.put("/b/{business_id}/payments/bank-accounts/{position}", response_model=PaymentSettingsOut, dependencies=SETTINGS)
def put_bank_account(position: Position, body: BankAccountIn, uow: BusinessUoW, clock: Today):
    """Saves the bank details printed on invoices (owner and admin). Invoices issued from now on carry them; invoices
    already issued never change. `version` must be the one read, 0 when none was saved (stale_record otherwise)."""
    _on(uow, clock)
    bank_accounts.put(uow, position, body.model_dump())
    return _settings(uow)


@router.delete("/b/{business_id}/payments/bank-accounts/{position}", response_model=PaymentSettingsOut, dependencies=SETTINGS)
def remove_bank_account(position: Position, uow: BusinessUoW, clock: Today, version: Annotated[int, Query(ge=1)]):
    """Removes the saved bank details (owner and admin). Invoices already issued keep theirs."""
    _on(uow, clock)
    bank_accounts.remove(uow, position, version)
    return _settings(uow)


# --- one invoice ------------------------------------------------------------------------------------------------------


class PaymentOut(BaseModel):
    id: str
    amount: str
    received_on: date
    mode: Literal["cash", "upi", "bank_transfer", "cheque", "card", "other"]
    mode_label: str
    reference: str | None
    note: str | None
    recorded_at: datetime
    removed: bool
    removed_reason: str | None
    removed_at: datetime | None


class InvoicePaymentsOut(BaseModel):
    document_id: str
    doc_number: str
    doc_date: date
    is_practice: bool
    total: str
    credited: str  # credit notes against the invoice
    debited: str  # debit notes against the invoice
    received: str  # payments not removed
    balance: str  # total + debited - credited - received; negative when more came in than is now due
    status: Literal["unpaid", "part_paid", "paid", "overpaid", "cancelled"]
    due_on: date  # the invoice's due date, else its date
    overdue_days: int  # 0 when nothing is due or the due date hasn't passed
    payments: list[PaymentOut]  # newest first, removed ones included and marked


def _state(s: dict) -> dict:
    m: payments.InvoiceMoney = s["money"]
    return {
        "document_id": str(m.id), "doc_number": m.doc_number, "doc_date": m.doc_date, "is_practice": m.is_practice,
        "total": _m(m.total), "credited": _m(m.credited), "debited": _m(m.debited), "received": _m(m.received),
        "balance": _m(m.balance), "status": m.status(), "due_on": m.due_on, "overdue_days": m.overdue_days(s["today"]),
        "payments": [{**p, "id": str(p["id"]), "amount": _m(p["amount"])} for p in s["payments"]],
    }


class PaymentIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: Annotated[str, Field(max_length=24)]  # rupees, up to 2 decimals, a string
    received_on: date | None = None  # today when left out
    mode: Literal["cash", "upi", "bank_transfer", "cheque", "card", "other"]
    reference: Annotated[str, Field(max_length=60)] | None = None
    note: Annotated[str, Field(max_length=300)] | None = None


class PaymentRemoveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: Annotated[str, Field(max_length=300)]


@router.get("/b/{business_id}/documents/{document_id}/payments", response_model=InvoicePaymentsOut,
            dependencies=VIEW)
def get_invoice_payments(document_id: str, uow: BusinessUoW, clock: Today):
    """An issued invoice's money: its total, notes, payments received, balance due, status and days overdue. A credit
    or debit note, another business's document or an unknown id is a 404."""
    _on(uow, clock)
    uow.become_read_only()
    return _state(payments.state(uow.tx, uow.principal.business_id, parse_id(document_id), clock.today()))


@router.post("/b/{business_id}/documents/{document_id}/payments", status_code=http.HTTP_201_CREATED, response_model=InvoicePaymentsOut,
             dependencies=MARK_PAID)
def record_payment(
    document_id: str,
    body: PaymentIn,
    request: Request,
    uow: BusinessUoW,
    clock: Today,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    """Records money received against an issued invoice (owner, admin, billing). Never more than the balance due
    (`more_than_due`), never on a cancelled invoice (`invoice_cancelled`), not dated in the future or before the
    invoice. The invoice never changes. The same key and body record one payment."""
    _on(uow, clock)
    did = parse_id(document_id)
    payload = body.model_dump(mode="json")
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"document_id": str(did), **payload},
                    operation=lambda: _state(payments.record(uow, did, payload, clock.today())))


@router.post("/b/{business_id}/payments/{payment_id}/remove", response_model=InvoicePaymentsOut,
             dependencies=MARK_PAID)
def remove_payment(
    payment_id: str,
    body: PaymentRemoveIn,
    request: Request,
    uow: BusinessUoW,
    clock: Today,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
):
    """Removes a payment recorded by mistake, with a reason (owner, admin, billing). The payment stays in the record,
    marked removed, and the balance goes back up. Removing twice is `already_removed`."""
    _on(uow, clock)
    pid = parse_id(payment_id)
    payload = body.model_dump(mode="json")
    return run_once(uow.tx, uow.principal.business_id, idempotency_key, method=request.method,
                    route=request.scope["route"].path, payload={"payment_id": str(pid), **payload},
                    operation=lambda: _state(payments.remove(uow, pid, payload, clock.today())))


# --- money owed -------------------------------------------------------------------------------------------------------


class AgeBucketsOut(BaseModel):
    not_due: str
    d1_30: str
    d31_60: str
    d61_90: str
    d90_plus: str


class CustomerOwedOut(BaseModel):
    customer_id: str | None  # null: cash sales with no customer chosen
    name: str | None
    gstin: str | None
    open_invoices: int
    owed: str
    overdue: str
    oldest_overdue_days: int
    practice: bool  # at least one of the open invoices is a practice one


class ReceivablesOut(BaseModel):
    today: date
    total: str
    overdue: str
    open_invoices: int
    overdue_invoices: int
    buckets: AgeBucketsOut  # by days past the due date
    customers: list[CustomerOwedOut]  # the page asked for; most overdue first unless sorted
    customer_count: int  # every customer who owes, whatever the page
    has_more: bool


OwedSort = Literal["customer", "-customer", "open_invoices", "-open_invoices", "overdue", "-overdue", "owed", "-owed"]


@router.get("/b/{business_id}/receivables", response_model=ReceivablesOut, dependencies=VIEW)
def get_receivables(
    uow: BusinessUoW,
    clock: Today,
    limit: Annotated[int | None, Query(ge=1, le=MAX_LIMIT)] = None,
    offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
    sort: OwedSort | None = None,
):
    """What customers still owe on issued invoices after notes and payments: totals, age buckets and one row per
    customer with a balance due. Read-only. `limit` and `offset` page the customers (all of them without a limit) and
    `sort` orders them (`-` for descending, #796); the totals and buckets always cover every customer."""
    _on(uow, clock)
    uow.become_read_only()
    r = payments.receivables(uow.tx, uow.principal.business_id, clock.today(), sort=sort, limit=limit,
                             offset=offset)
    return {**r, "total": _m(r["total"]), "overdue": _m(r["overdue"]),
            "buckets": {k: _m(v) for k, v in r["buckets"].items()},
            "customers": [{**c, "customer_id": None if c["customer_id"] is None else str(c["customer_id"]),
                           "owed": _m(c["owed"]), "overdue": _m(c["overdue"])} for c in r["customers"]]}


class OpenInvoiceOut(BaseModel):
    document_id: str
    doc_number: str
    doc_date: date
    due_on: date
    is_practice: bool
    total: str  # with debit notes added and credit notes taken off
    received: str
    balance: str
    overdue_days: int


class OpenInvoicesOut(BaseModel):
    customer_id: str | None
    name: str | None
    gstin: str | None
    owed: str
    invoices: list[OpenInvoiceOut]  # oldest due first


@router.get("/b/{business_id}/receivables/invoices", response_model=OpenInvoicesOut, dependencies=VIEW)
def get_open_invoices(
    uow: BusinessUoW,
    clock: Today,
    customer_id: Annotated[str | None, Query(max_length=40)] = None,
    cash: bool = False,
):
    """One customer's open invoices (`customer_id`), or those of cash sales with no customer (`cash=true`)."""
    _on(uow, clock)
    uow.become_read_only()
    if (customer_id is None) == (not cash):
        raise Deny("not_found")
    cid = None if cash else parse_id(customer_id)
    today = clock.today()
    b = uow.principal.business_id
    found = payments.customer_invoices(uow.tx, b, cid, today)
    name = gstin = None
    if cid is not None:
        row = payments.customer_name(uow.tx, cid)
        if row is None:
            raise Deny("not_found")
        name, gstin = row
    return {
        "customer_id": None if cid is None else str(cid), "name": name, "gstin": gstin,
        "owed": _m(sum((m.balance for m in found), payments.ZERO)),
        "invoices": [{"document_id": str(m.id), "doc_number": m.doc_number, "doc_date": m.doc_date,
                      "due_on": m.due_on, "is_practice": m.is_practice, "total": _m(m.total + m.debited - m.credited),
                      "received": _m(m.received), "balance": _m(m.balance), "overdue_days": m.overdue_days(today)}
                     for m in found],
    }
