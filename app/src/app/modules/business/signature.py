"""The business's optional invoice signature (#601, D-138): a picture of the authorised signatory's signature that prints
above "Authorised Signatory" on the invoices, credit notes and debit notes the business issues.

Behind the refdata switch `invoice.signature.enabled`, which ships off: while it is off the routes answer 404, finalize
records no signature and every PDF is exactly as before.

Insert-only versions in business.signatures (row-level security per business, PostgreSQL in AWS Mumbai, D-094): an
upload is a new row with the image, a removal a new row with none, and the latest row is the current one. Finalize
records the current row's id in the document's print snapshot (`signature_for_print`); the PDF builder reads that row
back by id (`signature_image`), so a later change or removal never changes a document already issued.

The picture is checked from its own bytes, never from a name or a declared type: PNG or JPEG only, at most
MAX_BYTES, its width and height read from the file's header within MAX_WIDTH x MAX_HEIGHT, and (#760) shaped like a
signature: SHAPE, from twice to eight times as wide as tall, since it prints in a 60 x 12 mm space. The web app trims the
empty margins and fits the picture to 600 x 200 before it sends it, so a fitting signature is far under these limits.
The renderer checks the type and size again before it prints it.
"""

import hashlib
from dataclasses import dataclass
from datetime import date, datetime
from fractions import Fraction

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.modules.refdata import RefdataMissing, value_on
from platform_common import audit
from platform_common.errors import Deny
from platform_common.ids import uuid7

from .frequency import BOUND
from .picture import Rules, check

SWITCH = "invoice.signature.enabled"
MAX_BYTES = 50 * 1024  # #760: was 100 KB; the space on the PDF is 60 x 12 mm
MAX_WIDTH, MAX_HEIGHT = 800, 300  # #760: was 1600 x 800; the web app sends at most 600 x 200
MIN_WIDTH, MIN_HEIGHT = 16, 8
SHAPE = (Fraction(2), Fraction(8))
MAX_BASE64 = (MAX_BYTES + 2) // 3 * 4
RULES = Rules(
    prefix="signature",
    max_bytes=MAX_BYTES,
    min_size=(MIN_WIDTH, MIN_HEIGHT),
    max_size=(MAX_WIDTH, MAX_HEIGHT),
    missing="Choose or draw a signature first.",
    type="Use a PNG or JPG picture of your signature.",
    too_large="The signature picture must be 50 KB or smaller.",
    dimensions=(f"The signature picture must be between {MIN_WIDTH} x {MIN_HEIGHT} and {MAX_WIDTH} x {MAX_HEIGHT}"
                " pixels. Crop it close around the signature."),
    shape=SHAPE,
    wrong_shape=("That picture isn't shaped like a signature. It must be 2 to 8 times as wide as it is tall."
                 " Sign on plain white paper and crop the photo close around the signature."),
)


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


def check_image(raw: str) -> tuple[str, bytes, int, int]:
    """(content type, bytes, width, height) for a base64 picture, or Invalid. Only what the bytes say counts."""
    return check(raw, RULES)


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
