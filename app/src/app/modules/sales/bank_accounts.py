"""The bank account a business prints on its invoices for NEFT, RTGS and IMPS, beside the UPI QR (#990, docs/PAYMENTS.md).

Kept and printed like the UPI ID (payments.py): behind the same switch `payments.enabled`, copied onto an invoice when it
is issued, so an invoice already issued never changes. Each part is independent: a business may save a UPI ID, a bank
account, both or neither, and the PDF shows what was saved.

A business has one account now. Accounts are rows with a position, and the print snapshot and the PDF input hold a list,
so a second account needs MAX_ACCOUNTS raised and a place on the settings screen, not a change to stored data.
"""

import re
import uuid
from datetime import date

from sqlalchemy import text

from platform_common import audit
from platform_common.errors import Conflict, Invalid
from platform_common.uow import UnitOfWork

MAX_ACCOUNTS = 1
ACCOUNT_TYPES = {
    "current": "Current",
    "savings": "Savings",
    "cash_credit": "Cash credit",
    "overdraft": "Overdraft",
}
# The IFSC's published shape: four letters for the bank, a zero, six letters or digits for the branch. Whether the branch
# exists, or the account is the seller's, is not checked: the screen shows the details once more before saving.
IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
# Banks' numbers differ in length and a few hold letters, so only what can't be an account number is refused.
ACCOUNT_NUMBER = re.compile(r"[A-Z0-9]{5,35}")
_COLUMNS = "account_name, account_number, ifsc, bank_name, branch, account_type"
# field: (longest, what to say when it is missing; None when it may be left out)
_TEXTS = {
    "account_name": (100, "Enter the name on the bank account"),
    "bank_name": (100, "Enter the bank's name"),
    "branch": (100, None),
}


def _business(uow: UnitOfWork) -> uuid.UUID:
    b = uow.principal.business_id
    assert b is not None
    return b


def listed(tx, business_id: uuid.UUID) -> list[dict]:
    """The saved accounts in the order they print."""
    return [dict(r._mapping) for r in tx.execute(
        text(f"select position, {_COLUMNS}, version from sales.bank_accounts where business_id = :b order by position"),
        {"b": business_id},
    )]


def shown(uow: UnitOfWork) -> list[dict]:
    """The accounts for the settings answer. Our support team sees only the end of the number."""
    rows = listed(uow.tx, _business(uow))
    if uow.principal.support_grant_id is not None:
        for r in rows:
            r["account_number"] = "••••" + r["account_number"][-4:]
    return rows


def _clean(body: dict) -> dict:
    out: dict = {}
    for field, (longest, missing) in _TEXTS.items():
        value = " ".join((body.get(field) or "").split()) or None
        if value is None and missing:
            raise Invalid(f"{field}_required", missing, field=field)
        if value is not None and len(value) > longest:
            raise Invalid(f"{field}_too_long", f"Enter up to {longest} characters", field=field)
        out[field] = value
    number = re.sub(r"[\s-]", "", body.get("account_number") or "").upper()
    if not ACCOUNT_NUMBER.fullmatch(number):
        raise Invalid("account_number_invalid", "Enter the account number as it is on your cheque or passbook",
                      field="account_number")
    ifsc = re.sub(r"\s", "", body.get("ifsc") or "").upper()
    if not IFSC.fullmatch(ifsc):
        raise Invalid("ifsc_invalid", "Enter the 11-character IFSC, like ABCD0123456. The fifth character is a zero",
                      field="ifsc")
    return {**out, "account_number": number, "ifsc": ifsc, "account_type": body.get("account_type") or None}


def _stale() -> Conflict:
    return Conflict("stale_record", "Someone changed the bank details since you opened them",
                    fix="Reload them and make your change again")


def put(uow: UnitOfWork, position: int, body: dict) -> None:
    """Saves the account at `position`. `version` is the one the user saw (0 when there was none)."""
    tx, b = uow.tx, _business(uow)
    values = {**_clean(body), "b": b, "p": position, "me": uow.principal.user_id, "v": body["version"]}
    if body["version"] == 0:
        # Two first saves at once: the second finds the first one's row and is told to reload.
        done = tx.execute(
            text(f"insert into sales.bank_accounts (business_id, position, {_COLUMNS}, updated_by)"
                 " values (:b, :p, :account_name, :account_number, :ifsc, :bank_name, :branch, :account_type, :me)"
                 " on conflict (business_id, position) do nothing returning version"), values).one_or_none()
    else:
        done = tx.execute(
            text("update sales.bank_accounts set account_name = :account_name, account_number = :account_number,"
                 " ifsc = :ifsc, bank_name = :bank_name, branch = :branch, account_type = :account_type,"
                 " version = version + 1, updated_by = :me, updated_at = now()"
                 " where business_id = :b and position = :p and version = :v returning version"), values).one_or_none()
    if done is None:
        raise _stale()
    audit.record(uow, "payments.bank_account_saved", "business", b)


def remove(uow: UnitOfWork, position: int, version: int) -> None:
    """Deletes the saved account. Invoices already issued keep their own copy."""
    tx, b = uow.tx, _business(uow)
    gone = tx.execute(
        text("delete from sales.bank_accounts where business_id = :b and position = :p and version = :v"
             " returning position"), {"b": b, "p": position, "v": version}).one_or_none()
    if gone is None:
        raise _stale()
    audit.record(uow, "payments.bank_account_removed", "business", b)


def print_banks(uow: UnitOfWork, today: date) -> dict:
    """What finalize adds to an invoice's print snapshot: `{"banks": [...]}` while the switch is on and an account is
    saved, else nothing, so the snapshot stays exactly what it was."""
    from .payments import enabled

    if not enabled(uow.tx, today):
        return {}
    rows = [{k: v for k, v in r.items() if k not in ("position", "version") and v is not None}
            for r in listed(uow.tx, _business(uow))]
    return {"banks": rows} if rows else {}


def print_block(banks: list | None) -> list[dict]:
    """The bank boxes of an invoice PDF, from what finalize copied onto the invoice."""
    return [{**b, **({"account_type": ACCOUNT_TYPES[b["account_type"]]} if b.get("account_type") else {})}
            for b in banks or []]
