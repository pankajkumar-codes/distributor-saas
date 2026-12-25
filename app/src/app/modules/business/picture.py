"""Checks a small picture a business uploads (#601 signature, #613 logo) from its own bytes, never from a name or a
declared type: PNG or JPEG only, a byte limit, and its width and height read from the file's header within bounds, and
(#760) its shape, width divided by height, within the bounds of the space it fills on the PDF.
"""

import base64
import binascii
import struct
from dataclasses import dataclass
from fractions import Fraction

from platform_common.errors import Invalid

PNG = b"\x89PNG\r\n\x1a\n"
JPEG = b"\xff\xd8\xff"
# JPEG start-of-frame markers carry the picture's height and width; C4 (Huffman), C8 and CC (arithmetic) are not frames.
_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


@dataclass(frozen=True)
class Rules:
    """What one kind of picture may be. `prefix` starts its error codes (`<prefix>_type`); the messages are the words
    the business sees for each code."""

    prefix: str
    max_bytes: int
    min_size: tuple[int, int]
    max_size: tuple[int, int]
    missing: str
    type: str
    too_large: str
    dimensions: str
    unreadable: str = "That file isn't a picture we can read."
    # #760: the smallest and largest width / height, and the words for a picture outside them (code `<prefix>_shape`).
    shape: tuple[Fraction, Fraction] | None = None
    wrong_shape: str = ""

    @property
    def max_base64(self) -> int:
        return (self.max_bytes + 2) // 3 * 4


def png_size(data: bytes) -> tuple[int, int] | None:
    # The first chunk of a PNG is IHDR: length 13, then width and height as big-endian 32-bit numbers.
    if len(data) < 33 or data[8:16] != b"\x00\x00\x00\x0dIHDR":
        return None
    return struct.unpack(">II", data[16:24])


def jpeg_size(data: bytes) -> tuple[int, int] | None:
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


def check(raw: str, rules: Rules) -> tuple[str, bytes, int, int]:
    """(content type, bytes, width, height) for a base64 picture (a data: URL is accepted too), or Invalid."""
    p = rules.prefix
    if not isinstance(raw, str) or not raw:
        raise Invalid(f"{p}_missing", rules.missing, field="image")
    if raw.startswith("data:"):
        raw = raw.partition(",")[2]
    if len(raw) > rules.max_base64:
        raise Invalid(f"{p}_too_large", rules.too_large, field="image")
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise Invalid(f"{p}_unreadable", rules.unreadable, field="image") from None
    if not data:
        raise Invalid(f"{p}_missing", rules.missing, field="image")
    if len(data) > rules.max_bytes:
        raise Invalid(f"{p}_too_large", rules.too_large, field="image")
    if data.startswith(PNG):
        content_type, size = "image/png", png_size(data)
    elif data.startswith(JPEG):
        content_type, size = "image/jpeg", jpeg_size(data)
    else:
        raise Invalid(f"{p}_type", rules.type, field="image")
    if size is None:
        raise Invalid(f"{p}_unreadable", rules.unreadable, field="image")
    width, height = size
    (min_w, min_h), (max_w, max_h) = rules.min_size, rules.max_size
    if not (min_w <= width <= max_w and min_h <= height <= max_h):
        raise Invalid(f"{p}_dimensions", rules.dimensions, field="image")
    if rules.shape is not None and not (rules.shape[0] <= Fraction(width, height) <= rules.shape[1]):
        raise Invalid(f"{p}_shape", rules.wrong_shape, field="image")
    return content_type, data, width, height
