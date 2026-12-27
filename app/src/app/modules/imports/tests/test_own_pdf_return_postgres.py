"""An own sales invoice PDF of the #852 layout, from upload to GSTR-1 (synthetic file only). Skipped unless PG_ADMIN_URL
is set. No demo flag: the layout is verified and its period and treatment rows apply from 28-Dec-2026."""

import uuid
from datetime import date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app import api as app_api
from app.modules.imports import readers
from app.modules.imports.readers import register_readers
from platform_common.clock import IST, FrozenClock, get_clock

from .conftest import PG_ADMIN_URL, as_user, ctx, user_id
from .fixtures.pdf import pdf
from .test_parse_postgres import GSTIN
from .test_pdf_own_layout import own_page
from .test_uploads_postgres import get, post, run_jobs, shop, upload  # noqa: F401  (the shop fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


@pytest.fixture(autouse=True)
def real_readers(monkeypatch):
    monkeypatch.delenv("DEMO_READERS", raising=False)
    readers.clear_for_tests()
    register_readers()
    yield
    readers.clear_for_tests()


def on_day(day):
    app_api.app.dependency_overrides[get_clock] = lambda: FrozenClock(datetime(*day, 12, tzinfo=IST))


def test_an_own_invoice_pdf_with_no_place_or_unit_printed_reaches_gstr1_once_a_unit_is_chosen(shop):  # noqa: F811
    from app.modules.filing.interface import build_return, instances_between, run_checks

    pg, biz, _ = shop
    on_day((2026, 12, 28))
    r = post(pg, f"/api/v1/b/{biz}/filing-profile/frequency", {"frequency": "monthly", "effective_from": "2026-07-01"},
             key=uuid.uuid4().hex)
    assert r.status_code in (200, 201), r.text
    upload(shop, "own_invoices_pdf", "inv.pdf", pdf([own_page(seller=GSTIN)]), "application/pdf")
    run_jobs(shop)
    (run_id,) = pg.owner.connect().execute(text("select id from imports.import_runs")).scalars().all()
    check = get(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm-check").json()
    assert check["can_confirm"] and check["included"] == 1, check
    done = post(pg, f"/api/v1/b/{biz}/runs/{run_id}/confirm", {"changed": []}, key=uuid.uuid4().hex)
    assert done.status_code == 200, done.text

    def build():
        with pg.app_rw.begin() as c:
            ctx(c, user_id(pg.owner, "alice"), biz)
            tx = Session(bind=c)
            inst = [i for i in instances_between(tx, GSTIN, date(2026, 11, 1), date(2026, 11, 30)) if i.form == "GSTR1"][0]
            b = build_return(tx, inst)
            return b, [f.code for f in run_checks(tx, b)]

    b, codes = build()
    (line,) = b.lines
    assert (line.pos_state_code, line.rate, line.uqc) == (GSTIN[:2], 18, "NA")
    assert "C-18" in codes  # no unit printed and none chosen yet
    ok = pg.client.put(f"/api/v1/b/{biz}/marketplace-settings/default-unit/own_invoices", json={"value": "NOS"},
                       headers=as_user("alice"))
    assert ok.status_code == 200, ok.text
    b, codes = build()
    assert "C-18" not in codes and [ln.uqc for ln in b.lines] == ["NOS"]
