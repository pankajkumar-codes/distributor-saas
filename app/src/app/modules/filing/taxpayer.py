"""#869: returns are prepared only for a regular taxpayer.

A composition taxpayer files CMP-08 and GSTR-4, not GSTR-1 or GSTR-3B (GSTR-1 FAQ Q7), and a casual or non-resident
taxable person files on another basis, so Kartaa's returns would be wrong for them. A business that said it is one of
those gets `taxpayer_type_not_supported` from every route that builds or exports a return or its worksheet. A business
not asked yet (it signed up before #869) keeps working; it is asked on its next visit. Marking a return filed and the
due-date list still work, so nobody is locked out of what they already have.
"""

from fastapi import Depends

from app.modules.business.interface import TAXPAYER_NOT_SUPPORTED, taxpayer_supported
from platform_common.errors import Conflict
from platform_common.uow import UnitOfWork, business_uow


def _regular_taxpayer(uow: UnitOfWork = Depends(business_uow, scope="function")) -> None:
    if not taxpayer_supported(uow.tx):
        raise Conflict("taxpayer_type_not_supported", TAXPAYER_NOT_SUPPORTED,
                       fix="If your registration is regular, change it in Business setup")


REGULAR = Depends(_regular_taxpayer)
