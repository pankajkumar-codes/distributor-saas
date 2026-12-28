"""Meesho's invoice list uploaded on the Meesho card (#903), on PostgreSQL as app_rw: kept for Table 13 with each row's
upload and sheet row, never a sale, and private to the business. Skipped unless PG_ADMIN_URL is set. Made-up numbers."""

import pytest

from sqlalchemy import text

from .conftest import PG_ADMIN_URL, ctx, new_business, scalar, user_id
from .test_doc_numbers import ROWS, workbook, zipped
from .test_uploads_postgres import get, run_jobs, upload
from .test_uploads_postgres import shop as _shop

shop = _shop  # the fixture, used by name

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def test_the_list_on_the_meesho_card_is_read_for_its_numbers_and_makes_no_run(shop):
    pg, biz, _ = shop
    book = workbook(*ROWS)
    up, _ = upload(shop, "meesho", "Tax_invoice_details.xlsx", book, XLSX)
    run_jobs(shop)
    got = get(pg, f"/api/v1/b/{biz}/uploads/{up}").json()
    assert (got["status"], got["run_id"], got["run_ids"], got["doc_numbers"]) == ("parsed", None, [], 3)
    assert scalar(pg.owner, "select count(*) from imports.import_runs where upload_id = :u", u=up) == 0
    # The same list again, in Meesho's zip this time: every row is kept with its own upload, and the view lists each once.
    up2, _ = upload(shop, "meesho", "TAX_INVOICE.zip", zipped(**{"a.pdf": b"%PDF-1.4", "Tax_invoice_details.xlsx": book}),
                    "application/zip")
    run_jobs(shop)
    assert get(pg, f"/api/v1/b/{biz}/uploads/{up2}").json()["doc_numbers"] == 3
    assert scalar(pg.owner, "select count(*) from imports.marketplace_doc_numbers where business_id = :b", b=biz) == 6
    assert scalar(pg.owner, "select count(*) from imports.v_marketplace_doc_numbers where business_id = :b", b=biz) == 3


def _seen_by(pg, sub, biz):
    with pg.app_rw.begin() as c:
        ctx(c, user_id(pg.owner, sub), biz)
        return c.execute(text("select count(*) from imports.v_marketplace_doc_numbers")).scalar()


def test_another_business_sees_none_of_the_numbers(shop):
    pg, biz, _ = shop
    upload(shop, "meesho", "Tax_invoice_details.xlsx", workbook(*ROWS), XLSX)
    run_jobs(shop)
    other = new_business(pg, "olga")
    assert _seen_by(pg, "olga", other) == 0
    assert _seen_by(pg, "alice", biz) == 3
