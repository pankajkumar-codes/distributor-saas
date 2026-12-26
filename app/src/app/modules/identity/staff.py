"""What a company account may open (D-187). The rule itself is identity.auth_staff_may in the database: the caller is a
company account with two-step sign-in on, and its role covers the area. Anyone else gets 404, as if the route did not
exist. A route takes the unit of work for its area, so it can't run without the check:

    @router.get("/staff/customers")
    def customers(uow: StaffNumbersUoW): ...
"""

from typing import Annotated

from fastapi import Depends
from sqlalchemy import text

from platform_common.errors import Deny
from platform_common.uow import MeUoW, UnitOfWork

AREAS = ("support", "numbers", "emails", "team")
ROLES = ("owner", "support", "marketing", "product")


def may(uow: UnitOfWork, area: str) -> bool:
    if area not in AREAS:
        raise ValueError(f"no such area: {area}")
    return bool(uow.tx.execute(text("select identity.auth_staff_may(:a)"), {"a": area}).scalar())


def _area(area: str):
    def staff_uow(uow: MeUoW) -> UnitOfWork:
        if not may(uow, area):
            raise Deny("not_found")
        return uow

    return staff_uow


StaffSupportUoW = Annotated[UnitOfWork, Depends(_area("support"), scope="function")]
StaffNumbersUoW = Annotated[UnitOfWork, Depends(_area("numbers"), scope="function")]
StaffEmailsUoW = Annotated[UnitOfWork, Depends(_area("emails"), scope="function")]
StaffTeamUoW = Annotated[UnitOfWork, Depends(_area("team"), scope="function")]
