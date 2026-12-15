"""One cap on the size of every request body the API reads (#739).

No route takes a file: files go straight to the object store with a signed URL that carries its own size limit. The
largest JSON body a screen sends is a logo picture (about 270 KB of base64), so anything over MAX_REQUEST_BODY is
refused with 413 `request_too_large` before it is parsed, whatever its content type. A declared Content-Length over
the cap is refused without reading; a body sent in chunks is counted as it arrives and refused once it passes the cap.

Production is also capped by AWS (Lambda takes at most 6 MB); this makes the same, smaller limit hold locally and in
the demo too, and keeps a signed-in user from making the server read megabytes into one field.
"""

import json

from platform_common.errors import AppError

MAX_REQUEST_BODY = 1_000_000  # bytes

# Paths the cap does not apply to: the local stand-in for S3's signed upload (served only when running locally),
# which takes the uploaded file itself and checks the signed size limit on its own.
EXEMPT_PATHS = ("/api/v1/dev/objects/upload",)


class TooLarge(AppError):
    status = 413


_REFUSAL = TooLarge("request_too_large", "This request is too large. Make the text shorter or the picture smaller.").body()


class BodyLimit:
    """Pure ASGI middleware: refuse a request body over `limit` bytes with 413; replay a smaller one to the app."""

    def __init__(self, app, limit: int = MAX_REQUEST_BODY, exempt: tuple[str, ...] = EXEMPT_PATHS):
        self.app = app
        self.limit = limit
        self.exempt = exempt

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope.get("path", "") in self.exempt:
            return await self.app(scope, receive, send)
        declared = _content_length(scope)
        if declared is not None and declared > self.limit:
            return await _respond(send)
        chunks, size = [], 0
        while True:
            message = await receive()
            if message["type"] != "http.request":  # the client went away: let the app see that
                return await self.app(scope, _once(message, receive), send)
            body = message.get("body", b"")
            size += len(body)
            if size > self.limit:
                return await _respond(send)
            chunks.append(body)
            if not message.get("more_body"):
                break
        return await self.app(scope, _once({"type": "http.request", "body": b"".join(chunks), "more_body": False},
                                           receive), send)  # fmt: skip


def _content_length(scope) -> int | None:
    for name, value in scope.get("headers", ()):
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


def _once(first, receive):
    """A receive() that answers `first` once, then hands over to the server's own receive (for disconnects)."""
    sent = False

    async def replay():
        nonlocal sent
        if not sent:
            sent = True
            return first
        return await receive()

    return replay


async def _respond(send):
    payload = json.dumps(_REFUSAL).encode()
    await send({"type": "http.response.start", "status": 413,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]})
    await send({"type": "http.response.body", "body": payload})
