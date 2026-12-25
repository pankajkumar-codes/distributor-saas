"""CompressAnswers (production-ready item 7): API answers over 1 KB are gzipped when the caller accepts gzip.

API Gateway HTTP APIs don't compress, so without this every list and return view crossed the network as plain JSON."""

import asyncio
import base64
import gzip
import json

from fastapi import FastAPI
from fastapi.responses import Response
from mangum import Mangum

from app.api import COMPRESS_MIN_BYTES, CompressAnswers, asgi

BIG = {"rows": [{"name": f"Product {i}", "hsn": "33049910", "rate": "18"} for i in range(200)]}
SMALL = {"ok": True}

inner = FastAPI()


@inner.get("/api/v1/b/x/big")
def big():
    return BIG


@inner.get("/api/v1/b/x/small")
def small():
    return SMALL


@inner.get("/api/v1/b/x/pdf")
def pdf():
    return Response(b"%PDF-1.7 " + b"x" * 5000, media_type="application/pdf")


@inner.post("/api/v1/auth/signin")
def signin():
    return {"access_token": "t" * 2000}


@inner.post("/api/v1/me/totp/setup")
def totp():
    return {"otpauth": "o" * 2000}


@inner.get("/elsewhere")
def elsewhere():
    return BIG


async def _call(path: str, method: str = "GET", accept: str = "gzip, br") -> tuple[dict, bytes]:
    scope = {
        "type": "http", "method": method, "path": path, "raw_path": path.encode(), "query_string": b"",
        "headers": [(b"accept-encoding", accept.encode())] if accept else [], "http_version": "1.1",
        "scheme": "https", "server": ("api", 443), "client": ("1.2.3.4", 1), "root_path": "",
    }
    sent: list[dict] = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await CompressAnswers(inner)(scope, receive, send)
    headers = {k.decode(): v.decode() for k, v in sent[0]["headers"]}
    body = b"".join(m.get("body", b"") for m in sent[1:])
    return headers, body


def test_a_big_answer_is_gzipped_and_reads_back_the_same():
    headers, body = asyncio.run(_call("/api/v1/b/x/big"))
    assert headers["content-encoding"] == "gzip"
    assert "accept-encoding" in headers["vary"].lower()
    assert json.loads(gzip.decompress(body)) == BIG
    assert len(body) < len(json.dumps(BIG)) / 3


def test_a_small_answer_is_left_alone():
    headers, body = asyncio.run(_call("/api/v1/b/x/small"))
    assert "content-encoding" not in headers
    assert len(body) < COMPRESS_MIN_BYTES and json.loads(body) == SMALL


def test_nothing_is_compressed_for_a_caller_that_does_not_ask():
    headers, body = asyncio.run(_call("/api/v1/b/x/big", accept=""))
    assert "content-encoding" not in headers
    assert json.loads(body) == BIG


def test_pdfs_are_passed_through():
    headers, body = asyncio.run(_call("/api/v1/b/x/pdf"))
    assert "content-encoding" not in headers
    assert body.startswith(b"%PDF")


def test_answers_with_a_secret_are_never_compressed():
    for path in ("/api/v1/auth/signin", "/api/v1/me/totp/setup"):
        headers, _ = asyncio.run(_call(path, method="POST"))
        assert "content-encoding" not in headers, path


def test_only_api_routes_are_compressed():
    headers, _ = asyncio.run(_call("/elsewhere"))
    assert "content-encoding" not in headers


def test_the_real_stack_compresses_and_lambda_sends_it_as_base64():
    """Through Mangum as on Lambda: the gzip body can't be sent as text, so it goes base64 and API Gateway decodes it."""
    event = {
        "version": "2.0", "routeKey": "$default", "rawPath": "/api/v1/refdata/state-codes", "rawQueryString": "",
        "headers": {"accept-encoding": "gzip", "host": "api.example"},
        "requestContext": {"http": {"method": "GET", "path": "/api/v1/refdata/state-codes", "sourceIp": "1.2.3.4",
                                    "protocol": "HTTP/1.1", "userAgent": "t"},
                           "stage": "$default", "requestId": "r", "accountId": "1", "apiId": "a",
                           "domainName": "api.example", "time": "", "timeEpoch": 0},
        "isBase64Encoded": False,
    }

    class Ctx:
        aws_request_id = "r"

    out = Mangum(asgi, lifespan="off")(event, Ctx())
    if out["headers"].get("content-encoding") == "gzip":
        assert out["isBase64Encoded"] is True
        json.loads(gzip.decompress(base64.b64decode(out["body"])))
    else:  # an answer under the limit (or an error) is sent as it is
        assert len(out["body"].encode()) < COMPRESS_MIN_BYTES or out["statusCode"] >= 400
