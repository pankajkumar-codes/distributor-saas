"""#739: BodyLimit refuses a request body over its cap, declared or streamed, and passes a smaller one on intact."""

import asyncio
import json

from platform_common.bodylimit import BodyLimit


def _run(limit, chunks, *, path="/api/v1/x", declared=None):
    seen = {}

    async def app(scope, receive, send):
        message = await receive()
        seen["body"] = message["body"]
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    messages = [{"type": "http.request", "body": c, "more_body": i < len(chunks) - 1} for i, c in enumerate(chunks)]
    pulled = []

    async def receive():
        pulled.append(1)
        return messages.pop(0) if messages else {"type": "http.disconnect"}

    sent = []

    async def send(message):
        sent.append(message)

    headers = [] if declared is None else [(b"content-length", str(declared).encode())]
    asyncio.run(BodyLimit(app, limit=limit)({"type": "http", "path": path, "headers": headers}, receive, send))
    return sent[0]["status"], seen.get("body"), sent, len(pulled)


def test_a_small_body_in_chunks_reaches_the_app_whole():
    status, body, _, _ = _run(10, [b"abc", b"def"])
    assert (status, body) == (200, b"abcdef")


def test_a_streamed_body_over_the_cap_is_refused_and_not_read_further():
    status, body, sent, pulled = _run(5, [b"abc", b"def", b"ghi"])
    assert status == 413 and body is None
    assert pulled == 2
    assert json.loads(sent[1]["body"])["error"]["code"] == "request_too_large"


def test_a_declared_length_over_the_cap_is_refused_without_reading():
    status, body, _, pulled = _run(5, [b"abc"], declared=6)
    assert (status, body, pulled) == (413, None, 0)


def test_the_body_at_exactly_the_cap_passes():
    assert _run(6, [b"abcdef"], declared=6)[0] == 200


def test_the_local_upload_stand_in_is_not_capped():
    status, body, _, _ = _run(2, [b"a file"], path="/api/v1/dev/objects/upload")
    assert (status, body) == (200, b"a file")
