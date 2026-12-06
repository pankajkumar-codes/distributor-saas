"""The invoice signature picture check (#601): PNG or JPEG only, judged from the bytes, size and dimensions bounded."""

import pytest

from app.modules.business.signature import MAX_BYTES, check_image
from platform_common.errors import Invalid

from .signature_images import b64, jpeg, png


def test_a_png_and_a_jpeg_are_read_from_their_own_bytes():
    assert check_image(b64(png(120, 40)))[::2] == ("image/png", 120)
    kind, data, width, height = check_image(b64(jpeg(300, 90)))
    assert (kind, width, height, data) == ("image/jpeg", 300, 90, jpeg(300, 90))
    assert check_image("data:image/png;base64," + b64(png()))[0] == "image/png"  # a canvas's data URL is fine


@pytest.mark.parametrize("raw, code", [
    ("", "signature_missing"),
    (None, "signature_missing"),
    ("@@not base64@@", "signature_unreadable"),
    (b64(b"GIF89a" + b"\x00" * 20), "signature_type"),
    (b64(b"<svg xmlns='http://www.w3.org/2000/svg'/>"), "signature_type"),
    (b64(b"%PDF-1.7"), "signature_type"),
    (b64(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40), "signature_unreadable"),  # no IHDR
    (b64(b"\xff\xd8\xff\xe0\x00\x02\xff\xda"), "signature_unreadable"),  # a scan before any frame
    (b64(png(4000, 40)), "signature_dimensions"),
    (b64(png(120, 900)), "signature_dimensions"),
    (b64(png(4, 4)), "signature_dimensions"),
    (b64(png() + b"\x00" * MAX_BYTES), "signature_too_large"),
])
def test_anything_else_is_refused_with_a_plain_code(raw, code):
    with pytest.raises(Invalid) as e:
        check_image(raw)
    assert e.value.code == code
