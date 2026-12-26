"""Support requests (issue #812, docs/SUPPORT_REQUESTS.md).

    /b/{business_id}/support/requests...   the customer's side, for members with support.request
    /support/requests...                   the internal team's side; anyone but a support account with two-step
                                           sign-in on gets the 404 of a route that doesn't exist
"""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field

from platform_common.idempotency import run_once
from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, MeUoW, UnitOfWork, parse_id

from . import support_requests as svc
from .api_auth import error_responses

router = APIRouter(tags=["support-requests"])

Status = Literal["open", "answered", "closed"]


class SupportRequestOut(BaseModel):
    id: uuid.UUID
    category: str
    category_label: str
    subject: str
    status: Status
    created_at: datetime
    last_message_at: datetime
    last_author: Literal["customer", "staff"]  # staff = the Kartaa team answered last
    closed_at: datetime | None
    mine: bool  # raised by the signed-in person


class SupportMessageOut(BaseModel):
    id: uuid.UUID
    author: Literal["customer", "staff"]
    body: str
    created_at: datetime
    mine: bool


class SupportRequestList(BaseModel):
    requests: list[SupportRequestOut]


class SupportRequestThread(BaseModel):
    request: SupportRequestOut
    messages: list[SupportMessageOut]


class NewSupportRequestIn(BaseModel):
    category: str = Field(min_length=2, max_length=40)
    category_label: str = Field(min_length=1, max_length=80)
    subject: str = Field(min_length=1, max_length=svc.SUBJECT_MAX)
    message: str = Field(min_length=1, max_length=svc.BODY_MAX)


class SupportMessageIn(BaseModel):
    message: str = Field(min_length=1, max_length=svc.BODY_MAX)


def _thread(pair) -> SupportRequestThread:
    req, msgs = pair
    return SupportRequestThread(request=SupportRequestOut(**req.__dict__),
                                messages=[SupportMessageOut(**m.__dict__) for m in msgs])


def _once(uow: UnitOfWork, request: Request, key: str | None, payload, operation):
    return run_once(uow.tx, uow.principal.business_id, key, method="POST", route=request.scope["route"].path,
                    payload=payload, operation=lambda: operation().model_dump(mode="json"))


CUSTOMER = [Depends(require(Permission.SUPPORT_REQUEST))]


@router.get("/b/{business_id}/support/requests", response_model=SupportRequestList, dependencies=CUSTOMER,
            responses=error_responses(404, 422))
def list_support_requests(uow: BusinessUoW, status: Status | None = None):
    """Newest activity first. Owners and admins see every request of the business; other roles their own."""
    return SupportRequestList(requests=[SupportRequestOut(**r.__dict__) for r in svc.list_mine(uow, status)])


@router.post("/b/{business_id}/support/requests", status_code=201, response_model=SupportRequestThread,
             dependencies=CUSTOMER, responses=error_responses(404, 409, 422))
def create_support_request(body: NewSupportRequestIn, uow: BusinessUoW, request: Request,
                           idempotency_key: str | None = Header(None)):
    """Raise a request. The category is a code from the app's list plus the words the customer saw."""
    return _once(uow, request, idempotency_key, body.model_dump(mode="json"), lambda: _thread(svc.create(
        uow, category=body.category, category_label=body.category_label, subject=body.subject, body=body.message)))


@router.get("/b/{business_id}/support/requests/{request_id}", response_model=SupportRequestThread,
            dependencies=CUSTOMER, responses=error_responses(404))
def get_support_request(request_id: str, uow: BusinessUoW):
    return _thread(svc.get(uow, parse_id(request_id)))


@router.post("/b/{business_id}/support/requests/{request_id}/messages", response_model=SupportRequestThread,
             dependencies=CUSTOMER, responses=error_responses(404, 409, 422))
def reply_to_support_request(request_id: str, body: SupportMessageIn, uow: BusinessUoW, request: Request,
                             idempotency_key: str | None = Header(None)):
    """Add a message. A request that was answered or closed is open again."""
    rid = parse_id(request_id)
    return _once(uow, request, idempotency_key, {"id": str(rid), **body.model_dump(mode="json")},
                 lambda: _thread(svc.reply(uow, rid, body.message)))


@router.post("/b/{business_id}/support/requests/{request_id}/close", response_model=SupportRequestThread,
             dependencies=CUSTOMER, responses=error_responses(404))
def close_support_request(request_id: str, uow: BusinessUoW):
    """The problem is solved. Safe to repeat; a later message opens it again."""
    return _thread(svc.close(uow, parse_id(request_id)))


@router.post("/b/{business_id}/support/requests/{request_id}/reopen", response_model=SupportRequestThread,
             dependencies=CUSTOMER, responses=error_responses(404))
def reopen_support_request(request_id: str, uow: BusinessUoW):
    """Open a solved request again, so the customer can write and the team sees it waiting (issue #844).
    Safe to repeat; a request that isn't solved is returned unchanged."""
    return _thread(svc.reopen(uow, parse_id(request_id)))


# --- Internal team ----------------------------------------------------------------------------------------------------


class StaffSupportRequestOut(BaseModel):
    id: uuid.UUID
    business_id: uuid.UUID
    business_name: str | None
    category: str
    category_label: str
    subject: str
    status: Status
    created_at: datetime
    last_message_at: datetime
    last_author: Literal["customer", "staff"]


class StaffSupportRequestList(BaseModel):
    requests: list[StaffSupportRequestOut]
    next_before_at: datetime | None  # pass with next_before_id for the next page
    next_before_id: uuid.UUID | None


class StaffSupportRequestDetail(StaffSupportRequestOut):
    requester_email: str | None
    closed_at: datetime | None


class StaffSupportMessageOut(BaseModel):
    id: uuid.UUID
    author: Literal["customer", "staff"]
    body: str
    created_at: datetime


class StaffSupportThread(BaseModel):
    request: StaffSupportRequestDetail
    messages: list[StaffSupportMessageOut]


class StaffReplyIn(BaseModel):
    message_id: uuid.UUID  # chosen by the team app; sending the same one twice adds one message
    message: str = Field(min_length=1, max_length=svc.BODY_MAX)


class StaffStatusIn(BaseModel):
    status: Status


def _staff(uow: UnitOfWork) -> None:
    svc.require_staff(uow.tx)


def _staff_thread(pair) -> StaffSupportThread:
    req, msgs = pair
    return StaffSupportThread(
        request=StaffSupportRequestDetail(**{k: v for k, v in req._mapping.items()
                                             if k in StaffSupportRequestDetail.model_fields}),
        messages=[StaffSupportMessageOut(**{k: v for k, v in m._mapping.items()
                                            if k in StaffSupportMessageOut.model_fields}) for m in msgs])


@router.get("/support/requests", response_model=StaffSupportRequestList, responses=error_responses(404, 422))
def staff_support_inbox(uow: MeUoW, status: Status | None = None, before_at: datetime | None = None,
                        before_id: uuid.UUID | None = None, limit: int = Query(50, ge=1, le=100)):
    """Every business's requests, latest activity first, for the internal team."""
    _staff(uow)
    rows = svc.inbox(uow.tx, status, before_at, before_id, limit)
    items = [StaffSupportRequestOut(**r._mapping) for r in rows]
    last = items[-1] if len(items) == limit else None
    return StaffSupportRequestList(requests=items, next_before_at=last.last_message_at if last else None,
                                   next_before_id=last.id if last else None)


@router.get("/support/requests/{request_id}", response_model=StaffSupportThread, responses=error_responses(404))
def staff_support_request(request_id: str, uow: MeUoW):
    _staff(uow)
    return _staff_thread(svc.for_staff(uow.tx, parse_id(request_id)))


@router.post("/support/requests/{request_id}/messages", response_model=StaffSupportThread,
             responses=error_responses(404, 409, 422))
def staff_reply_to_support_request(request_id: str, body: StaffReplyIn, uow: MeUoW):
    """Answer the customer: the request becomes answered, and the person who raised it gets an email with a link."""
    _staff(uow)
    return _staff_thread(svc.staff_reply(uow, parse_id(request_id), body.message_id, body.message))


@router.post("/support/requests/{request_id}/status", response_model=StaffSupportThread,
             responses=error_responses(404, 422))
def staff_set_support_request_status(request_id: str, body: StaffStatusIn, uow: MeUoW):
    _staff(uow)
    return _staff_thread(svc.staff_set_status(uow, parse_id(request_id), body.status))
