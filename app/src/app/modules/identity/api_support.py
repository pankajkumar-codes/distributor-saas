"""/api/v1/support/* (LLD-2 §6.2, §6.3): the businesses support may open now, and TOTP
recovery, for signed-in support users with TOTP on. Anyone else gets 404, as if the
routes didn't exist.

The TOTP routes open their own short transactions (service/support_totp.py) instead of
taking me_uow, because rate.hit must commit before the first one opens.
"""

import uuid
from datetime import datetime

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text

from platform_common.auth import current_caller
from platform_common.authprovider import AuthProvider
from platform_common.clock import Clock, get_clock
from platform_common.errors import request_id
from platform_common.mailer import Mailer

from .api_auth import CodeSent, _client_ip, _email, error_responses
from .api_grants import Section
from .providers import auth_provider, mailer
from .service import support_totp
from .staff import StaffSupportUoW

router = APIRouter(prefix="/support", tags=["support"])


class SupportGrant(BaseModel):
    grant_id: uuid.UUID
    business_id: uuid.UUID
    business_name: str
    given_at: datetime
    given_by: str | None  # who gave access: their name, or their email if they never set one
    reason: str | None  # what they asked for help with, in their words
    expires_at: datetime
    sections: list[Section]  # what they shared; empty on access given before sections could be chosen


class SupportGrants(BaseModel):
    grants: list[SupportGrant]


@router.get("/grants", response_model=SupportGrants, responses=error_responses(404))
def my_support_grants(uow: StaffSupportUoW):
    """The businesses whose owner has given support access now, soonest to end first, with what they shared.
    Support opens one at /b/{business_id}/..., read-only, until expires_at."""
    rows = uow.tx.execute(
        text("select grant_id, business_id, business_name, starts_at as given_at, given_by, reason, expires_at,"
             " identity.auth_support_grant_sections(grant_id, :sub) as sections"
             " from identity.auth_support_open_grants()"),
        {"sub": uow.principal.user_sub},
    ).all()
    # A grant made before the name was kept on it has none: say so plainly rather than fail the list.
    return SupportGrants(grants=[SupportGrant(**{**r._mapping, "business_name": r.business_name or "A business"}) for r in rows])


class RecoveryBody(BaseModel):
    email: str = Field(max_length=254)


class RecoveryConfirmBody(BaseModel):
    email: str = Field(max_length=254)
    code: str = Field(max_length=16)


@router.post("/totp-recovery", status_code=202, response_model=CodeSent, responses=error_responses(404, 422, 429))
def start_totp_recovery(
    body: RecoveryBody,
    request: Request,
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """Mails a code to the account if it has TOTP on. The reply is the same for any email,
    so support can't use it to learn who has an account or TOTP."""
    terms = support_totp.start(current_caller(request), _email(body.email), request_id(request), mail, clock.today())
    return CodeSent(code_ttl_minutes=terms.ttl_minutes, code_max_tries=terms.max_tries)


@router.post("/totp-recovery/confirm", status_code=204, responses=error_responses(400, 404, 422, 429))
def confirm_totp_recovery(
    body: RecoveryConfirmBody,
    request: Request,
    idp: Annotated[AuthProvider, Depends(auth_provider)],
    mail: Annotated[Mailer, Depends(mailer)],
    clock: Annotated[Clock, Depends(get_clock)],
):
    """The code the user read out. Right: the account's TOTP is off and every session of
    it ends. Wrong: 400 code_not_accepted, and the fifth wrong try voids the code."""
    support_totp.confirm(
        current_caller(request),
        _email(body.email),
        body.code,
        _client_ip(request),
        request_id(request),
        idp,
        mail,
        clock.today(),
    )
    return Response(status_code=204)
