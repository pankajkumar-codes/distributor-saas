"""The business's own invoicing switch (#814, D-186), asked before anything new is made here.

While it is off, a draft can't be started or saved, and no invoice, credit note, debit note or cancellation is made.
What was issued stays readable, downloads, takes payments and counts in returns, and a draft can still be read or
deleted. Every one of those writes asks here, so the screens' disabled buttons are never the control.
"""

from app.modules.business.interface import invoicing_enabled
from platform_common.errors import Conflict
from platform_common.uow import UnitOfWork


def require(uow: UnitOfWork) -> None:
    if not invoicing_enabled(uow.tx):
        raise Conflict("invoicing_off", "Invoicing is off for this business",
                       fix="An owner or admin can turn it on in Settings")
