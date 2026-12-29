"""Looking at a file that was uploaded (#950): the seller opens the bill or invoice itself before deciding about it.

A PDF or a picture gets a short-lived link to the stored file, which the browser draws, and a zip holding one purchase bill
a link to that bill (#956). A sheet or another zip has no picture; the page shows the rows Kartaa read from it instead (GET /runs/{id}/rows). Nothing is read or changed here."""

import uuid
from dataclasses import dataclass

from sqlalchemy import text

from platform_common import storage
from platform_common.errors import Deny
from platform_common.uow import UnitOfWork

# Where each kind of uploaded file is kept; fixed names, never from a request.
_TABLES = {"upload": "imports.uploads", "purchase": "imports.purchase_files", "own_ai": "imports.own_ai_files"}
_KINDS = {"pdf": "pdf", "jpg": "image", "jpeg": "image", "png": "image",
          "heic": "other", "heif": "other"}  # an iPhone photo: most browsers can't draw it, so it is offered to open


@dataclass(frozen=True)
class Preview:
    kind: str  # pdf, image, other (only to open), rows (a sheet or zip), gone (deleted, or never arrived)
    file_name: str
    url: str | None


def of(uow: UnitOfWork, table: str, file_id: uuid.UUID) -> Preview:
    business = uow.principal.business_id
    held = "coalesce(inner_name, file_name) as file_name, coalesce(inner_key, s3_key) as s3_key" if table == "upload" else "file_name, s3_key"
    row = uow.tx.execute(text(f"select {held} from {_TABLES[table]} where business_id = :b and id = :id"),
                         {"b": business, "id": file_id}).one_or_none()
    if row is None:
        raise Deny("not_found")
    kind = _KINDS.get(row.file_name.rsplit(".", 1)[-1].lower(), "rows")
    if kind == "rows":
        return Preview("rows", row.file_name, None)
    store, key = storage.get_store(), storage.check_key(business, row.s3_key)
    if store.head(business, key) is None:
        return Preview("gone", row.file_name, None)
    return Preview(kind, row.file_name, store.presign_get(business, key, download_name=row.file_name))


def purchase_file_of(uow: UnitOfWork, review_id: uuid.UUID) -> uuid.UUID:
    """The file a confirmed purchase bill was read from."""
    found = uow.tx.execute(
        text("select d.file_id from imports.purchase_reviews r join imports.purchase_drafts d on d.id = r.draft_id"
             " and d.business_id = r.business_id where r.business_id = :b and r.id = :r"),
        {"b": uow.principal.business_id, "r": review_id}).scalar_one_or_none()
    if found is None:
        raise Deny("not_found")
    return found
