"""#739: every text and list a client sends has an upper limit, and no request body over 1 MB is read.

Walks the OpenAPI document the way test_nul_everywhere does. Every string in a JSON body or a query string must carry
a maxLength, an enum, a bounded pattern or a date/uuid format; every array a maxItems; every open map a maxProperties.
A new route that forgets one fails here, naming the field. Headers are left out: Idempotency-Key and If-Match are
checked in code and API Gateway caps their size.
"""

import uuid

import pytest
from fastapi.testclient import TestClient

from app.api import app
from platform_common.bodylimit import MAX_REQUEST_BODY

SPEC = app.openapi()
SCHEMAS = SPEC["components"]["schemas"]
CLIENT = TestClient(app, raise_server_exceptions=False)


def _unbounded(schema: dict, path: str, seen: frozenset = frozenset()):
    ref = schema.get("$ref")
    if ref:
        name = ref.rsplit("/", 1)[1]
        if name not in seen:
            yield from _unbounded(SCHEMAS[name], name, seen | {name})
        return
    for key in ("anyOf", "oneOf", "allOf"):
        for part in schema.get(key, ()):
            yield from _unbounded(part, path, seen)
    kind = schema.get("type")
    if kind == "string" and not ({"maxLength", "enum", "const", "pattern"} & schema.keys()) \
            and schema.get("format") not in ("date", "date-time", "uuid"):
        yield path
    elif kind == "array":
        if "maxItems" not in schema:
            yield f"{path}[] (no maxItems)"
        yield from _unbounded(schema.get("items", {}), f"{path}[]", seen)
    elif kind == "object":
        extra = schema.get("additionalProperties")
        if isinstance(extra, dict):
            if "maxProperties" not in schema:
                yield f"{path}{{}} (no maxProperties)"
            yield from _unbounded(extra, f"{path}{{}}", seen)
            yield from _unbounded(schema.get("propertyNames", {}), f"{path}{{key}}", seen)
        for name, prop in schema.get("properties", {}).items():
            yield from _unbounded(prop, f"{path}.{name}", seen)


def _all_unbounded():
    found = set()
    for route, ops in SPEC["paths"].items():
        for method, op in ops.items():
            body = op.get("requestBody", {}).get("content", {}).get("application/json")
            if body:
                found.update(_unbounded(body["schema"], f"{method} {route}"))
            for p in op.get("parameters", []):
                if p["in"] == "query":
                    found.update(_unbounded(p["schema"], f"{method} {route} ?{p['name']}"))
    return sorted(found)


def test_every_text_list_and_map_a_client_sends_has_a_limit():
    assert _all_unbounded() == []


def test_the_walk_would_see_a_missing_limit():
    assert list(_unbounded({"type": "string"}, "x")) == ["x"]
    assert list(_unbounded({"type": "array", "items": {"type": "string", "maxLength": 3}}, "x")) == ["x[] (no maxItems)"]
    assert list(_unbounded({"type": "object", "additionalProperties": {"type": "integer"}}, "x")) == ["x{} (no maxProperties)"]


@pytest.mark.parametrize(("schema", "field", "too_long"), [
    ("UnlockIn", "reason", 501),
    ("ClearSubmittedIn", "reason", 501),
    ("AcceptChangedIn", "reason", 501),
    ("FiledIn", "arn", 65),  # an outer guard: lock.ARN_MAX (32) is checked in code with its own message
    ("CompletedIn", "arn", 65),
    ("ResolveIn", "note", 1001),  # likewise: runs.resolve refuses over 500 with note_too_long
    ("CancelIn", "duplicate_of", 17),
    ("CreditLineIn", "quantity", 25),
    ("DebitLineIn", "taxable", 25),
])
def test_the_audited_fields_publish_their_limit(schema, field, too_long):
    prop = SCHEMAS[schema]["properties"][field]
    limits = [s.get("maxLength") for s in (prop, *prop.get("anyOf", ())) if s.get("maxLength")]
    assert limits == [too_long - 1]


def test_a_body_over_the_cap_is_refused_with_413_before_anything_else():
    url = f"/api/v1/b/{uuid.uuid4()}/returns/{uuid.uuid4()}/unlock"
    r = CLIENT.post(url, content=b'{"reason": "' + b"x" * MAX_REQUEST_BODY + b'"}',
                    headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "request_too_large"


def test_a_body_under_the_cap_reaches_the_route():
    url = f"/api/v1/b/{uuid.uuid4()}/returns/{uuid.uuid4()}/unlock"
    r = CLIENT.post(url, json={"reason": "typed by mistake"})
    assert r.status_code != 413  # no session: the route's own refusal answers
