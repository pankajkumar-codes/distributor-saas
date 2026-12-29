"""Looking at an uploaded file (#950), on PostgreSQL as app_rw. Skipped unless PG_ADMIN_URL is set."""

import uuid

import pytest
from sqlalchemy import text

from platform_common.storage import get_store

from .conftest import PG_ADMIN_URL, new_business
from .fixtures import amazon
from .test_purchases_postgres import JPEG, confirm_body, invoice, read, send_file, shop  # noqa: F401  (a fixture)
from .test_uploads_postgres import get, post, upload
from .test_uploads_postgres import shop as plain_shop  # noqa: F401  (a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def look(shop_, path, sub="alice"):
    pg, biz, _ = shop_
    return get(pg, f"/api/v1/b/{biz}/{path}/preview", sub)


def test_a_bill_opens_from_its_file_and_from_the_confirmed_invoice(shop):  # noqa: F811
    pg, biz, _ = shop
    bill = invoice()
    f, (draft,) = read(shop, "bill.pdf", bill)
    out = look(shop, f"purchase-files/{f['id']}").json()
    assert (out["kind"], out["file_name"]) == ("pdf", "bill.pdf")
    assert pg.client.get(out["url"]).content == bill
    done = post(pg, f"/api/v1/b/{biz}/purchase-drafts/{draft['id']}/confirm", confirm_body(draft)).json()
    assert pg.client.get(look(shop, f"purchase-invoices/{done['review_id']}").json()["url"]).content == bill


def test_a_photo_a_sheet_and_an_iphone_photo_each_say_how_they_can_be_shown(shop):  # noqa: F811
    assert look(shop, f"purchase-files/{send_file(shop, 'bill.jpg', JPEG, 'image/jpeg')}").json()["kind"] == "image"
    assert look(shop, f"purchase-files/{send_file(shop, 'bill.heic', JPEG, 'image/heic')}").json()["kind"] == "other"
    sheet, _ = upload(shop, "amazon", "MTR_B2C.csv", amazon.b2c_good())
    assert look(shop, f"uploads/{sheet}").json() == {"kind": "rows", "file_name": "MTR_B2C.csv", "url": None}


def test_a_file_that_was_deleted_says_so(shop):  # noqa: F811
    pg, biz, _ = shop
    file_id = send_file(shop, "bill.pdf", invoice(), "application/pdf")
    with pg.owner.connect() as c:
        key = c.execute(text("select s3_key from imports.purchase_files where id = :i"), {"i": file_id}).scalar_one()
    get_store().delete(uuid.UUID(str(biz)), key)
    assert look(shop, f"purchase-files/{file_id}").json() == {"kind": "gone", "file_name": "bill.pdf", "url": None}


def test_nobody_outside_the_business_can_open_a_file(shop):  # noqa: F811
    pg, biz, _ = shop
    file_id = send_file(shop, "bill.pdf", invoice(), "application/pdf")
    sheet, _ = upload(shop, "own_invoices_pdf", "INV-1.pdf", invoice(), "application/pdf")
    other = new_business(pg, "mallory")
    for path in (f"purchase-files/{file_id}", f"uploads/{sheet}", f"own-ai-files/{file_id}", f"purchase-invoices/{file_id}"):
        assert look(shop, path, "mallory").status_code == 404
        assert get(pg, f"/api/v1/b/{other}/{path}/preview", "mallory").status_code == 404  # its own business, this file
    assert look(shop, f"uploads/{file_id}").status_code == 404  # a purchase file is not an upload
