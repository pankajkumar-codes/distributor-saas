"""Preview routes (#950): the seller looks at the file itself, wherever a decision or a figure came from it.

Members who may see uploads only. The support view can't open these: the files hold customers' names and addresses, so
none of the routes is in `platform_common.support_access`."""

from typing import Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from platform_common.permissions import Permission, require
from platform_common.uow import BusinessUoW, parse_id

from . import preview

router = APIRouter()
VIEW = [Depends(require(Permission.UPLOADS_VIEW))]


class FilePreviewOut(BaseModel):
    # pdf and image are drawn from `url`; other can only be opened from it; rows is a sheet or zip, shown as the rows read
    # from it; gone means the stored file was deleted or never arrived.
    kind: Literal["pdf", "image", "other", "rows", "gone"]
    file_name: str
    url: str | None  # good for a minute


def _out(p: preview.Preview) -> FilePreviewOut:
    return FilePreviewOut(kind=p.kind, file_name=p.file_name, url=p.url)


@router.get("/b/{business_id}/uploads/{upload_id}/preview", response_model=FilePreviewOut, dependencies=VIEW)
def preview_upload(upload_id: str, uow: BusinessUoW):
    return _out(preview.of(uow, "upload", parse_id(upload_id)))


@router.get("/b/{business_id}/purchase-files/{file_id}/preview", response_model=FilePreviewOut, dependencies=VIEW)
def preview_purchase_file(file_id: str, uow: BusinessUoW):
    return _out(preview.of(uow, "purchase", parse_id(file_id)))


@router.get("/b/{business_id}/purchase-invoices/{review_id}/preview", response_model=FilePreviewOut, dependencies=VIEW)
def preview_purchase_invoice(review_id: str, uow: BusinessUoW):
    """The bill a confirmed purchase invoice was typed or read from."""
    return _out(preview.of(uow, "purchase", preview.purchase_file_of(uow, parse_id(review_id))))


@router.get("/b/{business_id}/own-ai-files/{file_id}/preview", response_model=FilePreviewOut, dependencies=VIEW)
def preview_own_ai_file(file_id: str, uow: BusinessUoW):
    return _out(preview.of(uow, "own_ai", parse_id(file_id)))
