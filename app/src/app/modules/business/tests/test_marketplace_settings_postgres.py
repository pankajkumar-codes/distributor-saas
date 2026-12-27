"""The marketplace settings (D-127, issue #544, slice F1) on PostgreSQL as app_rw: Flipkart's GSTIN for the seller's state,
checked and saved as a new version only when it changes, who may save it, and another business's value out of reach.
Skipped unless PG_ADMIN_URL points at a disposable server."""

import pytest

from app.modules.business.gstin import check_character

from .conftest import PG_ADMIN_URL, as_user, scalar
from .test_create_business_postgres import create
from .test_profile_api_postgres import actions, add_member, biz, url  # noqa: F401 (biz is a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def gstin(state="19", mid="AABCX1234M", entity="1", fourteen="C"):
    head = f"{state}{mid}{entity}{fourteen}"
    return head + check_character(head)


def get(pg, bid, sub="alice"):
    return pg.client.get(url(bid, "/marketplace-settings"), headers=as_user(sub))


def put(pg, bid, value, sub="alice"):
    return pg.client.put(url(bid, "/marketplace-settings/flipkart-gstin"), headers=as_user(sub), json={"value": value})


def rows(pg):
    return scalar(pg.owner, "select count(*) from business.marketplace_settings")


def test_nothing_is_set_until_the_seller_enters_it(biz):  # noqa: F811
    pg, bid = biz
    assert get(pg, bid).json()["flipkart_gstin"] == {"marketplace": "flipkart", "value": None, "warnings": []}


def test_a_good_gstin_is_saved_once_audited_and_read_back(biz):  # noqa: F811
    pg, bid = biz
    value = gstin()
    r = put(pg, bid, f" {value.lower()} ")
    assert r.status_code == 200, r.text
    assert r.json() == {"marketplace": "flipkart", "value": value, "warnings": []}
    assert get(pg, bid).json()["flipkart_gstin"]["value"] == value
    assert put(pg, bid, value).status_code == 200 and rows(pg) == 1  # the same value again adds no version
    assert "business.marketplace_operator_gstin_set" in actions(pg, bid)
    other = gstin(mid="AABCY5678N")
    assert put(pg, bid, other).status_code == 200 and rows(pg) == 2  # a change is a new version, the old row stays
    assert get(pg, bid).json()["flipkart_gstin"]["value"] == other


def test_a_bad_gstin_is_refused_and_nothing_is_saved(biz):  # noqa: F811
    pg, bid = biz
    good = gstin()
    for bad, code in (("19AABCX1234M1C", "gstin_length"), (good[:-1] + ("0" if good[-1] != "0" else "1"), "gstin_check_char"),
                      ("99" + good[2:], "gstin_state")):
        r = put(pg, bid, bad)
        assert r.status_code == 422, (bad, r.text)
    assert rows(pg) == 0


def test_another_state_or_a_non_tcs_character_is_a_warning_and_still_saves(biz):  # noqa: F811
    pg, bid = biz  # the business is in West Bengal (19)
    r = put(pg, bid, gstin(state="29"))
    assert r.status_code == 200 and len(r.json()["warnings"]) == 1 and "state's code" in r.json()["warnings"][0]
    r = put(pg, bid, gstin(fourteen="Z"))
    assert r.status_code == 200 and len(r.json()["warnings"]) == 1 and "14th character" in r.json()["warnings"][0]
    assert get(pg, bid).json()["flipkart_gstin"]["warnings"] == r.json()["warnings"]


def test_only_an_owner_or_admin_may_save_and_another_business_sees_nothing(biz):  # noqa: F811
    pg, bid = biz
    add_member(pg, bid, "bill", "billing")
    add_member(pg, bid, "cathy", "ca")
    for sub in ("bill", "cathy"):
        assert put(pg, bid, gstin(), sub=sub).status_code == 404 and get(pg, bid, sub=sub).status_code == 200
    assert put(pg, bid, gstin()).status_code == 200
    r = create(pg.client, sub="bob")
    assert r.status_code == 201, r.text
    assert get(pg, r.json()["business_id"], sub="bob").json()["flipkart_gstin"]["value"] is None
    assert get(pg, bid, sub="bob").status_code == 404


def put_unit(pg, bid, marketplace, value, sub="alice"):
    return pg.client.put(url(bid, f"/marketplace-settings/default-unit/{marketplace}"), headers=as_user(sub), json={"value": value})


def test_a_default_unit_is_chosen_from_the_portal_list_once_per_marketplace(biz):  # noqa: F811
    pg, bid = biz
    assert get(pg, bid).json()["default_units"] == {"amazon": None, "flipkart": None, "meesho": None, "own_invoices": None}
    assert put_unit(pg, bid, "meesho", "ZZZ").status_code == 422
    assert put_unit(pg, bid, "meesho", "").status_code == 422
    assert put_unit(pg, bid, "nobody", "PCS").status_code in (404, 422)
    assert put_unit(pg, bid, "meesho", "pcs").json() == {"marketplace": "meesho", "value": "PCS"}
    assert put_unit(pg, bid, "meesho", "PCS").status_code == 200
    assert scalar(pg.owner, "select count(*) from business.marketplace_settings where setting = 'default_unit'") == 1
    assert put_unit(pg, bid, "meesho", "NOS").status_code == 200  # a change is a new version
    assert get(pg, bid).json()["default_units"] == {"amazon": None, "flipkart": None, "meesho": "NOS", "own_invoices": None}
    assert "business.marketplace_default_unit_set" in actions(pg, bid)
    add_member(pg, bid, "bill", "billing")
    assert put_unit(pg, bid, "meesho", "PCS", sub="bill").status_code in (403, 404)


def test_own_invoices_have_their_own_default_unit_for_pdfs_that_print_none(biz):  # noqa: F811  # #852
    pg, bid = biz
    assert put_unit(pg, bid, "own_invoices", "ZZZ").status_code == 422
    assert put_unit(pg, bid, "own_invoices", "nos").json() == {"marketplace": "own_invoices", "value": "NOS"}
    assert get(pg, bid).json()["default_units"] == {"amazon": None, "flipkart": None, "meesho": None, "own_invoices": "NOS"}


def put_amazon(pg, bid, value, sub="alice"):
    return pg.client.put(url(bid, "/marketplace-settings/amazon-gstin"), headers=as_user(sub), json={"value": value})


def test_amazons_gstin_is_its_own_setting_with_the_same_checks_and_who_may_save_it(biz):  # noqa: F811  # #626 A7
    pg, bid = biz
    assert get(pg, bid).json()["amazon_gstin"] == {"marketplace": "amazon", "value": None, "warnings": []}
    value = gstin(mid="AABCA1234A")
    r = put_amazon(pg, bid, value)
    assert r.status_code == 200 and r.json() == {"marketplace": "amazon", "value": value, "warnings": []}, r.text
    assert get(pg, bid).json()["amazon_gstin"]["value"] == value and get(pg, bid).json()["flipkart_gstin"]["value"] is None
    assert put_amazon(pg, bid, value[:-1] + ("0" if value[-1] != "0" else "1")).status_code == 422
    same = put(pg, bid, value)  # the same GSTIN for Flipkart: saved, with a warning (A7)
    assert same.status_code == 200 and any("another marketplace" in w for w in same.json()["warnings"])
    add_member(pg, bid, "bill", "billing")
    assert put_amazon(pg, bid, value, sub="bill").status_code == 404
    r = create(pg.client, sub="bob")
    assert get(pg, r.json()["business_id"], sub="bob").json()["amazon_gstin"]["value"] is None
    assert put_amazon(pg, bid, value, sub="bob").status_code == 404


def test_meesho_needs_no_operator_gstin_setting(biz):  # noqa: F811
    pg, bid = biz
    r = pg.client.put(url(bid, "/marketplace-settings/meesho-gstin"), headers=as_user("alice"), json={"value": gstin()})
    assert r.status_code in (404, 405)
