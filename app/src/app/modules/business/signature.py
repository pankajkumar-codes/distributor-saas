"""The business's optional invoice signature (#601, D-135): a picture of the authorised signatory's signature that prints
above "Authorised Signatory" on the invoices, credit notes and debit notes the business issues.

Behind the refdata switch `invoice.signature.enabled`, which ships off: while it is off the routes answer 404, finalize
records no signature and every PDF is exactly as before.

Insert-only versions in business.signatures (row-level security per business, PostgreSQL in AWS Mumbai, D-094): an
upload is a new row with the image, a removal a new row with none, and the latest row is the current one. Finalize
records the current row's id in the document's print snapshot (`signature_for_print`); the PDF builder reads that row
back by id (`signature_image`), so a later change or removal never changes a document already issued.

The picture is checked from its own bytes, never from a name or a declared type: PNG or JPEG only, at most
MAX_BYTES, and its width and height read from the file's header within MAX_WIDTH x MAX_HEIGHT. The renderer checks the
type and size again before it prints it.
"""

import base64
import binascii
import hashlib
import struct
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.refdata import RefdataMissing, value_on
from platform_common import audit
from platform_common.errors import Deny, Invalid
from platform_common.ids import uuid7

from .frequency import BOUND

SWITCH = "invoice.signature.enabled"
MAX_BYTES = 100 * 1024
MAX_WIDTH, MAX_HEIGHT = 1600, 800
MIN_WIDTH, MIN_HEIGHT = 16, 8
MAX_BASE64 = (MAX_BYTES + 2) // 3 * 4
_PNG = b"\x89PNG\r\n\x1a\n"
_JPEG = b"\xff\xd8\xff"
# JPEG start-of-frame markers carry the picture's height and width; C4 (Huffman), C8 and CC (arithmetic) are not frames.
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


@dataclass(frozen=True)
class Signature:
    id: str
    content_type: str
    image: bytes
    width: int
    height: int
    created_at: datetime


def enabled(tx: Session, on: date) -> bool:
    """The platform switch on `on`. A date before its first row is off."""
    try:
        return value_on(tx, SWITCH, on) is True
    except RefdataMissing:
        return False


def require_enabled(tx: Session, on: date) -> None:
    """While the switch is off the signature routes are the same 404 as an unknown route."""
    if not enabled(tx, on):
        raise Deny("not_found")


def _png_size(data: bytes) -> tuple[int, int] | None:
    # The first chunk of a PNG is IHDR: length 13, then width and height as big-endian 32-bit numbers.
    if len(data) < 33 or data[8:16] != b"\x00\x00\x00\x0dIHDR":
        return None
    return struct.unpack(">II", data[16:24])


def _jpeg_size(data: bytes) -> tuple[int, int] | None:
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            return None
        marker = data[i + 1]
        if marker == 0xFF:  # fill byte
            i += 1
            continue
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:  # markers with no length
            i += 2
            continue
        (length,) = struct.unpack(">H", data[i + 2 : i + 4])
        if length < 2:
            return None
        if marker in _SOF:
            if i + 9 > len(data):
                return None
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return width, height
        if marker in (0xD9, 0xDA):  # end of image, or the scan began before any frame header
            return None
        i += 2 + length
    return None


def check_image(raw: str) -> tuple[str, bytes, int, int]:
    """(content type, bytes, width, height) for a base64 picture, or Invalid. Only what the bytes say counts."""
    if not isinstance(raw, str) or not raw:
        raise Invalid("signature_missing", "Choose or draw a signature first.", field="image")
    if raw.startswith("data:"):
        raw = raw.partition(",")[2]
    if len(raw) > MAX_BASE64:
        raise Invalid("signature_too_large", "The signature picture must be 100 KB or smaller.", field="image")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise Invalid("signature_unreadable", "That file isn't a picture we can read.", field="image") from None
    if not data:
        raise Invalid("signature_missing", "Choose or draw a signature first.", field="image")
    if len(data) > MAX_BYTES:
        raise Invalid("signature_too_large", "The signature picture must be 100 KB or smaller.", field="image")
    if data.startswith(_PNG):
        content_type, size = "image/png", _png_size(data)
    elif data.startswith(_JPEG):
        content_type, size = "image/jpeg", _jpeg_size(data)
    else:
        raise Invalid("signature_type", "Use a PNG or JPG picture of your signature.", field="image")
    if size is None:
        raise Invalid("signature_unreadable", "That file isn't a picture we can read.", field="image")
    width, height = size
    if not (MIN_WIDTH <= width <= MAX_WIDTH and MIN_HEIGHT <= height <= MAX_HEIGHT):
        raise Invalid("signature_dimensions",
                      f"The signature picture must be between {MIN_WIDTH} x {MIN_HEIGHT} and {MAX_WIDTH} x {MAX_HEIGHT}"
                      " pixels. Crop it close around the signature.", field="image")
    return content_type, data, width, height


def _row(r) -> Signature | None:
    if r is None or r.image is None:
        return None
    return Signature(str(r.id), r.content_type, bytes(r.image), r.width, r.height, r.created_at)


def current(tx: Session) -> Signature | None:
    """The bound business's signature now, or None (never set, or removed). Ids are uuid7, so the newest id is the
    latest version."""
    r = tx.execute(text(f"select id, content_type, image, width, height, created_at from business.signatures"
                        f" where {BOUND} order by id desc limit 1")).first()
    return _row(r)


def signature_for_print(tx: Session, on: date) -> str | None:
    """The id finalize records in a document's print snapshot: the current signature's, while the switch is on."""
    if not enabled(tx, on):
        return None
    sig = current(tx)
    return None if sig is None else sig.id


def signature_image(tx: Session, business_id, signature_id: str) -> tuple[str, bytes] | None:
    """(content type, bytes) of one recorded signature of `business_id`, or None. The query names the business, and
    row-level security also keeps another business's rows out of reach."""
    r = tx.execute(text("select id, content_type, image, width, height, created_at from business.signatures"
                        " where business_id = :b and id = cast(:i as uuid)"), {"b": business_id, "i": signature_id}).first()
    sig = _row(r)
    return None if sig is None else (sig.content_type, sig.image)


def save(uow, raw: str) -> Signature:
    """Saves a new signature as a new version, unless it is the same picture as the current one."""
    content_type, data, width, height = check_image(raw)
    digest = hashlib.sha256(data).hexdigest()
    tx, p = uow.tx, uow.principal
    now = current(tx)
    if now is not None and hashlib.sha256(now.image).hexdigest() == digest:
        return now
    tx.execute(
        text("insert into business.signatures (id, business_id, content_type, image, width, height, sha256, created_by)"
             " values (:i, :b, :t, :img, :w, :h, :s, :u)"),
        {"i": uuid7(), "b": p.business_id, "t": content_type, "img": data, "w": width, "h": height, "s": digest,
         "u": p.user_id})
    audit.record(uow, "business.signature_set", "business", p.business_id,
                 data={"content_type": content_type, "bytes": len(data)})
    return current(tx)


def remove(uow) -> None:
    """Removes the signature from documents issued from now on. Documents already issued keep theirs."""
    tx, p = uow.tx, uow.principal
    if current(tx) is None:
        return
    tx.execute(text("insert into business.signatures (id, business_id, created_by) values (:i, :b, :u)"),
               {"i": uuid7(), "b": p.business_id, "u": p.user_id})
    audit.record(uow, "business.signature_removed", "business", p.business_id)
