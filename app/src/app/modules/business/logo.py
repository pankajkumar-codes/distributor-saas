"""The business's optional invoice logo (#613): a picture that prints at the top left of the invoices, credit notes and
debit notes the business issues, beside the document's title.

Behind the refdata switch `invoice.logo.enabled`, which ships off: while it is off the routes answer 404, finalize
records no logo and every PDF is exactly as before.

Built like the signature (#601, D-138). Insert-only versions in business.logos (row-level security per business,
PostgreSQL in AWS Mumbai, D-094): an upload is a new row with the picture, a removal a new row with none, and the latest
row is the current one. Finalize records the current row's id in the document's print snapshot (`logo_for_print`); the
PDF builder reads that row back by id (`logo_image`), so a later change or removal never changes a document already
issued.

The picture is checked from its own bytes (picture.check): PNG or JPEG only, at most MAX_BYTES, and its width and
height read from the file's header within MIN_SIZE and MAX_SIZE, and (#760) square or wider than tall: SHAPE, from
0.9 (a square cropped a little short) to 4 times as wide as tall, since it prints at most 50 mm wide and 18 mm tall
beside the business's name. The renderer checks the type and size again (with the old 200 KB limit, so a logo saved
before #760 still prints).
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

SWITCH = "invoice.logo.enabled"
MAX_BYTES = 100 * 1024  # #760: was 200 KB
MIN_SIZE = (16, 16)
MAX_SIZE = (800, 400)  # #760: was 2000 x 2000; the web app sends at most 720 x 360
SHAPE = (Fraction(9, 10), Fraction(4))
RULES = Rules(
    prefix="logo",
    max_bytes=MAX_BYTES,
    min_size=MIN_SIZE,
    max_size=MAX_SIZE,
    missing="Choose your logo first.",
    type="Use a PNG or JPG picture of your logo.",
    too_large="The logo must be 100 KB or smaller.",
    dimensions="The logo must be between 16 x 16 and 800 x 400 pixels.",
    shape=SHAPE,
    wrong_shape=("The logo must be square or wider than it is tall, up to 4 times as wide. Use your business logo,"
                 " not a photo."),
)
MAX_BASE64 = RULES.max_base64


@dataclass(frozen=True)
class Logo:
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
    """While the switch is off the logo routes are the same 404 as an unknown route."""
    if not enabled(tx, on):
        raise Deny("not_found")


def check_image(raw: str) -> tuple[str, bytes, int, int]:
    """(content type, bytes, width, height) for a base64 picture, or Invalid. Only what the bytes say counts."""
    return check(raw, RULES)


def _row(r) -> Logo | None:
    if r is None or r.image is None:
        return None
    return Logo(str(r.id), r.content_type, bytes(r.image), r.width, r.height, r.created_at)


def current(tx: Session) -> Logo | None:
    """The bound business's logo now, or None (never set, or removed). Ids are uuid7, so the newest id is the latest
    version."""
    r = tx.execute(text(f"select id, content_type, image, width, height, created_at from business.logos"
                        f" where {BOUND} order by id desc limit 1")).first()
    return _row(r)


def logo_for_print(tx: Session, on: date) -> str | None:
    """The id finalize records in a document's print snapshot: the current logo's, while the switch is on."""
    if not enabled(tx, on):
        return None
    logo = current(tx)
    return None if logo is None else logo.id


def logo_for_file(tx: Session, on: date) -> tuple[str, bytes, int, int] | None:
    """The bound business's current logo for a file it downloads (a stock list), as (content type, bytes, width,
    height), while the switch is on; else None."""
    if not enabled(tx, on):
        return None
    logo = current(tx)
    return None if logo is None else (logo.content_type, logo.image, logo.width, logo.height)


def logo_image(tx: Session, business_id, logo_id: str) -> tuple[str, bytes] | None:
    """(content type, bytes) of one recorded logo of `business_id`, or None. The query names the business, and
    row-level security also keeps another business's rows out of reach."""
    r = tx.execute(text("select id, content_type, image, width, height, created_at from business.logos"
                        " where business_id = :b and id = cast(:i as uuid)"), {"b": business_id, "i": logo_id}).first()
    logo = _row(r)
    return None if logo is None else (logo.content_type, logo.image)


def save(uow, raw: str) -> Logo:
    """Saves a new logo as a new version, unless it is the same picture as the current one."""
    content_type, data, width, height = check_image(raw)
    digest = hashlib.sha256(data).hexdigest()
    tx, p = uow.tx, uow.principal
    now = current(tx)
    if now is not None and hashlib.sha256(now.image).hexdigest() == digest:
        return now
    tx.execute(
        text("insert into business.logos (id, business_id, content_type, image, width, height, sha256, created_by)"
             " values (:i, :b, :t, :img, :w, :h, :s, :u)"),
        {"i": uuid7(), "b": p.business_id, "t": content_type, "img": data, "w": width, "h": height, "s": digest,
         "u": p.user_id})
    audit.record(uow, "business.logo_set", "business", p.business_id,
                 data={"content_type": content_type, "bytes": len(data)})
    return current(tx)


def remove(uow) -> None:
    """Removes the logo from documents issued from now on. Documents already issued keep theirs."""
    tx, p = uow.tx, uow.principal
    if current(tx) is None:
        return
    tx.execute(text("insert into business.logos (id, business_id, created_by) values (:i, :b, :u)"),
               {"i": uuid7(), "b": p.business_id, "u": p.user_id})
    audit.record(uow, "business.logo_removed", "business", p.business_id)
