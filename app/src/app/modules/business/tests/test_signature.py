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
    (b64(png(801, 200)), "signature_dimensions"),  # #760: at most 800 x 300
    (b64(png(600, 301)), "signature_dimensions"),
    (b64(png(355, 200)), "signature_shape"),  # #760: a photo, not a signature
    (b64(png(199, 100)), "signature_shape"),
    (b64(png(800, 99)), "signature_shape"),
    (b64(jpeg(400, 300)), "signature_shape"),
    (b64(png() + b"\x00" * MAX_BYTES), "signature_too_large"),
])
def test_anything_else_is_refused_with_a_plain_code(raw, code):
    with pytest.raises(Invalid) as e:
        check_image(raw)
    assert e.value.code == code


@pytest.mark.parametrize("width, height", [(200, 100), (800, 100), (600, 200), (16, 8), (600, 75)])
def test_a_signature_shaped_picture_is_taken(width, height):  # #760: 2 to 8 times as wide as tall
    assert check_image(b64(png(width, height)))[2:] == (width, height)


def test_a_signature_is_at_most_50_kb():  # #760
    assert MAX_BYTES == 50 * 1024
    with pytest.raises(Invalid) as e:
        check_image(b64(png() + b"\x00" * (MAX_BYTES - len(png()) + 1)))
    assert e.value.code == "signature_too_large"
