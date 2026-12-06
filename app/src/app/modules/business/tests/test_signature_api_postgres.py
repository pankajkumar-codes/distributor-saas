"""The invoice signature routes (#601, D-138) on PostgreSQL as app_rw: switched off by default, saved as insert-only
versions, checked from the picture's bytes, owner and admin only for changes, and another business's signature out of
reach. Made-up pictures. Skipped unless PG_ADMIN_URL points at a disposable server."""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from .conftest import PG_ADMIN_URL, as_user, scalar
from .signature_images import b64, jpeg, png
from .test_create_business_postgres import create
from .test_profile_api_postgres import actions, add_member, biz, url  # noqa: F401 (biz is a fixture)

pytestmark = pytest.mark.skipif(not PG_ADMIN_URL, reason="PG_ADMIN_URL not set")


def flip_signature(pg, on: bool):
    """Turns invoice.signature.enabled on or off as test setup. A new refdata.loads row rebuilds the app's snapshot."""
    with pg.owner.connect() as c:
        c.execute(text("update refdata.values set value = :v where key = 'invoice.signature.enabled'"),
                  {"v": "true" if on else "false"})
        c.execute(text("insert into refdata.loads (id, git_sha, files, rows_inserted, rows_closed, rows_updated)"
                       " values (:i, 'test', '{}', 0, 0, 1)"), {"i": uuid.uuid4()})


@pytest.fixture()
def signing(biz):  # noqa: F811
    pg, bid = biz
    flip_signature(pg, True)
    try:
        yield pg, bid
    finally:
        flip_signature(pg, False)


def get(pg, bid, sub="alice"):
    return pg.client.get(url(bid, "/signature"), headers=as_user(sub))


def put(pg, bid, image, sub="alice"):
    return pg.client.put(url(bid, "/signature"), headers=as_user(sub), json={"image": image})


def delete(pg, bid, sub="alice"):
    return pg.client.delete(url(bid, "/signature"), headers=as_user(sub))


def rows(pg):
    return scalar(pg.owner, "select count(*) from business.signatures")


def test_the_feature_ships_switched_off(biz):  # noqa: F811
    pg, bid = biz
    assert get(pg, bid).json() == {"available": False, "signature": None}
    assert put(pg, bid, b64(png())).status_code == 404
    assert delete(pg, bid).status_code == 404
    assert rows(pg) == 0


def test_a_signature_is_saved_once_read_back_replaced_and_removed_as_new_versions(signing):
    pg, bid = signing
    assert get(pg, bid).json() == {"available": True, "signature": None}
    r = put(pg, bid, b64(png(120, 40)))
    assert r.status_code == 200, r.text
    got = r.json()["signature"]
    assert (got["content_type"], got["width"], got["height"]) == ("image/png", 120, 40)
    assert got["image"] == "data:image/png;base64," + b64(png(120, 40))
    assert get(pg, bid).json()["signature"] == got
    assert put(pg, bid, b64(png(120, 40))).status_code == 200 and rows(pg) == 1  # the same picture adds no version
    assert put(pg, bid, b64(jpeg(300, 90))).json()["signature"]["content_type"] == "image/jpeg" and rows(pg) == 2
    r = delete(pg, bid)
    assert r.status_code == 200 and r.json() == {"available": True, "signature": None} and rows(pg) == 3
    assert delete(pg, bid).status_code == 200 and rows(pg) == 3  # nothing to remove adds nothing
    assert actions(pg, bid).count("business.signature_set") == 2
    assert actions(pg, bid).count("business.signature_removed") == 1
    with pg.owner.connect() as c:
        data = c.execute(text("select data from platform.audit_log where action = 'business.signature_set'"
                              " order by id limit 1")).scalar()
    assert set(data) == {"content_type", "bytes"}  # never the picture


@pytest.mark.parametrize("image, code", [
    (b64(b"GIF89a" + b"\x00" * 20), "signature_type"),
    ("not base64 at all", "signature_unreadable"),
    (b64(png(4000, 40)), "signature_dimensions"),
])
def test_a_bad_picture_is_refused_and_nothing_is_saved(signing, image, code):
    pg, bid = signing
    r = put(pg, bid, image)
    assert r.status_code == 422 and r.json()["error"]["code"] == code, r.text
    assert rows(pg) == 0


def test_a_body_over_the_limit_is_refused_before_it_is_read(signing):
    pg, bid = signing
    r = put(pg, bid, "A" * 200_000)
    assert r.status_code == 422 and rows(pg) == 0


def test_only_owners_and_admins_change_it_and_every_member_can_see_it(signing):
    pg, bid = signing
    add_member(pg, bid, "adam", "admin")
    add_member(pg, bid, "bill", "billing")
    add_member(pg, bid, "cathy", "ca")
    assert put(pg, bid, b64(png()), sub="adam").status_code == 200
    for sub in ("bill", "cathy"):
        assert put(pg, bid, b64(jpeg()), sub=sub).status_code == 404
        assert delete(pg, bid, sub=sub).status_code == 404
        assert get(pg, bid, sub=sub).json()["signature"]["content_type"] == "image/png"
    assert rows(pg) == 1


def test_another_business_can_not_read_or_change_it(signing):
    pg, bid = signing
    assert put(pg, bid, b64(png())).status_code == 200
    r = create(pg.client, sub="bob")
    assert r.status_code == 201, r.text
    other = r.json()["business_id"]
    assert get(pg, bid, sub="bob").status_code == 404
    assert put(pg, bid, b64(jpeg()), sub="bob").status_code == 404
    assert delete(pg, bid, sub="bob").status_code == 404
    assert get(pg, other, sub="bob").json() == {"available": True, "signature": None}  # bob's own has none
    assert rows(pg) == 1


def test_the_table_is_insert_only_for_the_app(signing):
    pg, bid = signing
    assert put(pg, bid, b64(png())).status_code == 200
    with pg.app_rw.connect() as c:
        c.execute(text("select set_config('app.tenant_id', :b, false)"), {"b": str(bid)})
        for sql in ("update business.signatures set image = null", "delete from business.signatures"):
            with pytest.raises(DBAPIError):
                with c.begin_nested():
                    c.execute(text(sql))
