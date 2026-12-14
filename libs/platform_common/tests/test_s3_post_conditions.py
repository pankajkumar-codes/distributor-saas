"""The S3 store's presigned POST (H-4, #69 review nit 4): an exact key, the size range and
the Content-Type as conditions, and the 5-minute expiry. boto3 is never loaded: a stand-in
module takes its place, and the client records what it was asked to sign."""

import sys
import types
import uuid

from platform_common.storage import POST_EXPIRY_SECONDS, key_for


class _Client:
    def __init__(self):
        self.calls = []

    def generate_presigned_post(self, **kwargs):
        self.calls.append(kwargs)
        return {"url": "https://bucket.example/", "fields": {"key": kwargs["Key"], **kwargs["Fields"]}}


def test_the_post_is_pinned_to_its_key_size_type_and_expiry(monkeypatch):
    monkeypatch.setitem(sys.modules, "boto3", types.ModuleType("boto3"))
    monkeypatch.delitem(sys.modules, "platform_common.aws", raising=False)
    from platform_common.aws import S3ObjectStore

    client = _Client()
    business = uuid.uuid4()
    key = key_for(business, "uploads", uuid.uuid4())
    S3ObjectStore("bucket", client=client).presign_post(business, key, max_bytes=1234, content_type="text/csv")
    (call,) = client.calls
    assert call["Key"] == key  # boto3 turns Key into an exact {"key": ...} condition, never starts-with
    assert call["Conditions"] == [["content-length-range", 1, 1234], {"Content-Type": "text/csv"}]
    assert not any(isinstance(c, list) and c[0] == "starts-with" for c in call["Conditions"])
    assert call["Fields"] == {"Content-Type": "text/csv"} and call["ExpiresIn"] == POST_EXPIRY_SECONDS == 300
    monkeypatch.delitem(sys.modules, "platform_common.aws")


class _Lister:
    """list_objects_v2 pages and delete_objects batches, recorded."""

    def __init__(self, keys_by_prefix):
        self.keys, self.deleted = keys_by_prefix, []

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        lister = self

        class _P:
            def paginate(self, Bucket, Prefix):  # noqa: N803 (boto3's names)
                keys = lister.keys.get(Prefix, [])
                for i in range(0, max(len(keys), 1), 1500):
                    yield {"Contents": [{"Key": k} for k in keys[i:i + 1500]]} if keys else {}

        return _P()

    def delete_objects(self, Bucket, Delete):  # noqa: N803
        assert len(Delete["Objects"]) <= 1000 and Delete["Quiet"] is True
        self.deleted.extend(o["Key"] for o in Delete["Objects"])
        return {}


def test_deleting_a_business_lists_each_area_prefix_and_deletes_in_batches(monkeypatch):
    """Issue #699 part 3: every object under <area>/b/<business>/, at most 1,000 keys per call."""
    monkeypatch.setitem(sys.modules, "boto3", types.ModuleType("boto3"))
    monkeypatch.delitem(sys.modules, "platform_common.aws", raising=False)
    from platform_common.aws import S3ObjectStore
    from platform_common.storage import business_prefixes

    business = uuid.uuid4()
    by_area = {p.split("/")[0]: p for p in business_prefixes(business)}
    uploads, documents = by_area["uploads"], by_area["documents"]
    keys = {uploads: [f"{uploads}{i}" for i in range(2500)], documents: [f"{documents}a", f"{documents}b"]}
    client = _Lister(keys)
    assert S3ObjectStore("bucket", client=client).delete_business(business) == 2502
    assert sorted(client.deleted) == sorted(keys[uploads] + keys[documents])
def test_list_objects_reads_every_page_of_one_business_prefix(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setitem(sys.modules, "boto3", types.ModuleType("boto3"))
    monkeypatch.delitem(sys.modules, "platform_common.aws", raising=False)
    from platform_common.aws import S3ObjectStore

    when = datetime(2026, 10, 5, tzinfo=UTC)
    asked = []

    class _Pages:
        def paginate(self, **kwargs):
            asked.append(kwargs)
            return [{"Contents": [{"Key": "k1", "LastModified": when, "Size": 3}]}, {},
                    {"Contents": [{"Key": "k2", "LastModified": when, "Size": 4}]}]

    class _Lists:
        def get_paginator(self, name):
            assert name == "list_objects_v2"
            return _Pages()

    business = uuid.uuid4()
    got = S3ObjectStore("bucket", client=_Lists()).list_objects(business, "uploads")
    assert asked == [{"Bucket": "bucket", "Prefix": f"uploads/b/{business}/"}]  # the trailing slash: this business only
    assert [(o.key, o.modified, o.size) for o in got] == [("k1", when, 3), ("k2", when, 4)]
    monkeypatch.delitem(sys.modules, "platform_common.aws")
