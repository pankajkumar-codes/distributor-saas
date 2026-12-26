"""Home asks a person once about tips and offers by email, after the first invoice with a live number (issue #839).

Made-up data. Skipped unless PG_ADMIN_URL points at a disposable server.
"""

import uuid

import pytest
from sqlalchemy import text

from .conftest import PG_ADMIN_URL, as_user, scalar
from .test_finalize_live_postgres import flip_live, live  # noqa: F401
from .test_finalize_postgres import fin, ready_draft, shop, switch  # noqa: F401

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def asks(pg, biz, sub="alice"):
    r = pg.client.get(f"/api/v1/b/{biz}/home", headers=as_user(sub))
    assert r.status_code == 200, r.text
    return r.json()["ask_tips"]


def answer(pg, on, sub="alice", **extra):
    r = pg.client.put("/api/v1/me/tips", headers=as_user(sub), json={"on": on, **extra})
    assert r.status_code == 204, r.text


def opted_in(pg, sub="alice"):
    return scalar(pg.owner, "select tips_opt_in from identity.users where cognito_sub = :s", s=sub)


def answers(pg):
    with pg.owner.connect() as c:
        return [tuple(r) for r in c.execute(text("select agreed, source from identity.consents order by id"))]


def test_a_practice_invoice_does_not_ask(shop):  # noqa: F811
    pg, biz, _ = shop
    switch(pg, True)
    r = fin(pg, biz, ready_draft(pg, biz))
    assert r.status_code in (200, 201), r.text
    assert asks(pg, biz) is False


@pytest.mark.parametrize("yes", [True, False])
def test_the_first_live_invoice_asks_once_and_either_answer_is_final(live, yes):  # noqa: F811
    pg, biz = live
    flip_live(pg, True)
    assert asks(pg, biz) is False  # nothing issued yet
    fin(pg, biz, ready_draft(pg, biz)).json()
    assert (asks(pg, biz), asks(pg, biz, "bill")) == (True, True)
    answer(pg, yes, asked=True)
    assert (asks(pg, biz), opted_in(pg)) == (False, yes)
    assert (asks(pg, biz, "bill"), opted_in(pg, "bill")) == (True, False)  # each person answers for themselves
    answer(pg, not yes, asked=True)  # another tab, still showing the question
    assert opted_in(pg) is yes
    assert answers(pg) == [(yes, "ask")]
    answer(pg, not yes)  # Settings still changes it, and the question stays away
    assert (opted_in(pg), asks(pg, biz)) == (not yes, False)
    assert answers(pg)[1:] == [(not yes, "settings")]


def test_someone_who_turned_it_off_in_settings_is_not_asked(live):  # noqa: F811
    pg, biz = live
    flip_live(pg, True)
    fin(pg, biz, ready_draft(pg, biz)).json()
    answer(pg, True)
    answer(pg, False)
    assert asks(pg, biz) is False


def test_an_empty_box_at_sign_up_does_not_stop_the_question_and_another_business_does_not_count(live):  # noqa: F811
    pg, biz = live
    flip_live(pg, True)
    fin(pg, biz, ready_draft(pg, biz)).json()
    with pg.owner.begin() as c:
        c.execute(text("insert into identity.consents (id, user_id, kind, agreed, wording, source)"
                       " select :i, id, 'tips', false, 'x', 'signup' from identity.users where cognito_sub = 'alice'"),
                  {"i": uuid.uuid4()})
    assert asks(pg, biz) is True
    other = pg.client.post("/api/v1/b", headers={**as_user("bob"), "Idempotency-Key": uuid.uuid4().hex}, json={
        "registration": {"kind": "gstin", "gstin": "27AAPFU0939F1ZV"}, "legal_name": "Other Traders LLP",
        "trade_name": "Other Traders", "turnover_band": "up_to_threshold", "einvoice_history": "no",
        "address": {"line1": "2 Other Road", "city": "Pune", "pin": "411001", "state_code": "27"},
    }).json()["business_id"]
    assert asks(pg, other, "bob") is False
