"""Storage keys and LocalObjectStore (HLD §6.5 H-4). The fake applies the policy S3 would;
whether S3 itself does is QA's staging check. No AWS here."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest

from platform_common.clock import FrozenClock
from platform_common.errors import Deny
from platform_common.storage import (
    AREAS,
    LocalObjectStore,
    UploadRefused,
    business_prefixes,
    check_key,
    content_disposition,
    key_for,
)

A, B = uuid.uuid4(), uuid.uuid4()


@pytest.fixture()
def store(tmp_path):
    return LocalObjectStore(tmp_path, clock=FrozenClock(datetime(2026, 10, 27, 10, tzinfo=UTC)))


def test_keys_are_made_under_the_business_prefix_and_checked_against_it():
    obj = uuid.uuid4()
    key = key_for(A, "uploads", obj)
    assert key == f"uploads/b/{A}/{obj}"
    assert key_for(A, "branding", obj, "clean.png").endswith("/clean.png")
    assert check_key(A, key) == key
    for bad in (key_for(B, "uploads", obj), f"uploads/b/{A}/{obj}/../x", f"uploads/b/{A}/{obj}/..",
                f"uploads/b/{A}/../../{obj}", f"secrets/b/{A}/{obj}", f"b/{A}/uploads/{obj}",
                f"uploads/b/{str(A).upper()}/{obj}", f"uploads/b/{B}/{obj}/{A}", "", None):
        with pytest.raises(Deny):
            check_key(A, bad)
    with pytest.raises(ValueError):
        key_for(A, "secrets", obj)
    with pytest.raises(ValueError):
        key_for(A, "uploads", obj, "../x")


def post(store, *, size=10, content_type="text/csv", max_bytes=100, **override):
    key = key_for(A, "uploads", uuid.uuid4())
    p = store.presign_post(A, key, max_bytes=max_bytes, content_type=content_type)
    fields = {**p.fields, **override}
    return key, p, fields, b"x" * size


def test_an_upload_within_the_policy_is_stored(store):
    key, p, fields, data = post(store)
    assert p.url == "/api/v1/dev/objects/upload" and fields["key"] == key
    assert p.expires_at == datetime(2026, 10, 27, 10, 5, tzinfo=UTC)  # 5 minutes
    assert store.receive_post(fields, data) == key
    info = store.head(A, key)
    assert (info.size, info.content_type) == (10, "text/csv")
    assert store.get_bytes(A, key) == data


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"size": 101}, "size"),  # the limit + 1 byte
        ({"size": 0}, "size"),
        ({"key": f"uploads/b/{A}/{uuid.uuid4()}"}, "key"),  # a different key than the one signed
        ({"Content-Type": "text/html"}, "content_type"),
        ({"policy": "e30"}, "signature"),  # a policy the client wrote
    ],
)
def test_an_upload_outside_the_policy_is_refused_and_nothing_is_stored(store, kwargs, reason):
    size = kwargs.pop("size", 10)
    key, _, fields, data = post(store, size=size, **kwargs)
    with pytest.raises(UploadRefused) as e:
        store.receive_post(fields, data)
    assert e.value.reason == reason
    assert store.head(A, key) is None


def test_an_upload_at_the_limit_is_accepted_and_after_five_minutes_refused(store):
    key, _, fields, data = post(store, size=100)
    store.receive_post(fields, data)
    key, _, fields, data = post(store)
    store.clock.advance(timedelta(minutes=5))
    with pytest.raises(UploadRefused, match="expired"):
        store.receive_post(fields, data)


def test_a_policy_signed_by_another_process_is_refused(tmp_path, store):
    _, _, fields, data = post(store)
    other = LocalObjectStore(tmp_path, clock=store.clock)
    with pytest.raises(UploadRefused, match="signature"):
        other.receive_post(fields, data)


def test_presigning_or_reading_another_business_key_is_refused(store):
    key = key_for(B, "uploads", uuid.uuid4())
    for call in (lambda: store.presign_post(A, key, max_bytes=10), lambda: store.presign_get(A, key),
                 lambda: store.head(A, key), lambda: store.get_bytes(A, key), lambda: store.delete(A, key),
                 lambda: store.put(A, key, b"x", "text/plain")):
        with pytest.raises(Deny):
            call()


def test_a_download_link_works_for_60_seconds(store):
    key = key_for(A, "documents", uuid.uuid4())
    store.put(A, key, b"%PDF", "application/pdf")
    url = store.presign_get(A, key, download_name="INV-1.pdf")
    token = url.rsplit("/", 1)[1]
    assert store.open_get(token) == (b"%PDF", "application/pdf", "INV-1.pdf")
    store.clock.advance(timedelta(seconds=60))
    with pytest.raises(UploadRefused, match="expired"):
        store.open_get(token)


def test_delete_removes_the_object(store):
    key = key_for(A, "exports", uuid.uuid4())
    store.put(A, key, b"data", "application/zip")
    store.delete(A, key)
    assert store.head(A, key) is None
    with pytest.raises(KeyError):
        store.get_bytes(A, key)


def test_deleting_a_business_removes_its_objects_in_every_area_and_nothing_else(store):
    """Issue #699 part 3: erasing a closed business."""
    mine = [key_for(A, area, uuid.uuid4()) for area in ("uploads", "documents", "branding", "data-exports")]
    mine.append(key_for(A, "documents", uuid.uuid4(), "clean.png"))
    theirs = key_for(B, "uploads", uuid.uuid4())
    for k in mine:
        store.put(A, k, b"x", "application/octet-stream")
    store.put(B, theirs, b"y", "text/csv")
    assert store.delete_business(A) == 5
    assert all(store.head(A, k) is None for k in mine)
    assert store.get_bytes(B, theirs) == b"y"
    assert store.delete_business(A) == 0  # nothing left: a second run is harmless


def test_business_prefixes_cover_every_app_area_but_render_input():
    prefixes = business_prefixes(A)
    assert all(p.endswith(f"/b/{A}/") for p in prefixes)
    assert {p.split("/")[0] for p in prefixes} == AREAS - {"render-input"}

def test_list_objects_gives_one_business_and_area_with_times_and_no_metadata_files(store):
    import os

    mine = [key_for(A, "uploads", uuid.uuid4()), key_for(A, "uploads", uuid.uuid4(), "a.csv")]
    for key in (*mine, key_for(A, "exports", uuid.uuid4()), key_for(B, "uploads", uuid.uuid4())):
        store.put(A if f"/{A}/" in key else B, key, b"12345", "text/csv")
    when = datetime(2026, 10, 5, 4, 30, tzinfo=UTC)
    os.utime(store.root / mine[0], (when.timestamp(), when.timestamp()))
    listed = store.list_objects(A, "uploads")
    assert sorted(o.key for o in listed) == sorted(mine) and {o.size for o in listed} == {5}
    assert next(o for o in listed if o.key == mine[0]).modified == when
    assert store.list_objects(uuid.uuid4(), "uploads") == []
    with pytest.raises(ValueError):
        store.list_objects(A, "nowhere")


def test_download_names_keep_unicode_and_cannot_break_the_header():
    assert content_disposition("INV-1.pdf") == "attachment; filename=\"INV-1.pdf\"; filename*=UTF-8''INV-1.pdf"
    header = content_disposition('বাংলা "Store"\r\n.pdf')
    assert header == ("attachment; filename=\" Store.pdf\"; "
                      "filename*=UTF-8''%E0%A6%AC%E0%A6%BE%E0%A6%82%E0%A6%B2%E0%A6%BE%20Store.pdf")


def test_render_input_is_an_area_and_its_keys_are_the_renderer_s():
    """D-042: the worker makes render-input keys with key_for, and the renderer
    (renderer/renderer/inputs.py, which can't import platform_common) must accept exactly
    those and refuse every other area."""
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[3] / "renderer" / "renderer" / "inputs.py"
    spec = importlib.util.spec_from_file_location("renderer_inputs", path)
    inputs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(inputs)

    biz, obj = uuid.uuid4(), uuid.uuid4()
    for name in (None, "input.json"):
        key = key_for(biz, "render-input", obj, name)
        assert key.startswith(f"render-input/b/{biz}/{obj}")
        assert check_key(biz, key) == key
        assert inputs.check_input_key(key) == key and inputs.business_of(key) == str(biz)
    for area in ("uploads", "documents", "exports", "branding"):
        with pytest.raises(ValueError):
            inputs.check_input_key(key_for(biz, area, obj))
    for bad in ("render", "input", "render-", "-input", "render--input"):
        with pytest.raises(Deny):
            check_key(biz, f"{bad}/b/{biz}/{obj}")


@pytest.mark.parametrize("text", ["é", "٣١٤", "\ud800", "aé.b"])
def test_non_ascii_policy_signature_or_link_is_a_refusal_not_a_crash(store, text):
    _, _, fields, data = post(store)
    with pytest.raises(UploadRefused, match="signature"):
        store.receive_post({**fields, "signature": text}, data)
    with pytest.raises(UploadRefused, match="signature"):
        store.receive_post({**fields, "policy": text}, data)
    with pytest.raises(UploadRefused, match="signature"):
        store.open_get(f"{text}.{text}")
    with pytest.raises(UploadRefused, match="signature"):
        store.open_get(text)


@pytest.mark.parametrize("key", ["../outside", f"uploads/b/{A}/../../../../outside", "/etc/passwd"])
def test_the_store_itself_refuses_a_path_outside_its_folder(store, key):  # #981: even past check_key
    with pytest.raises(UploadRefused) as e:
        store._path(key)
    assert e.value.reason == "path"
    obj = uuid.uuid4()
    assert store._path(key_for(A, "uploads", obj)).is_relative_to(store.root.resolve())
