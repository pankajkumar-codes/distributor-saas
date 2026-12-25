"""The invoice logo picture check (#613): PNG or JPEG only, judged from the bytes, size and dimensions bounded. The
signature (#601) shares the same checker with its own limits and words."""

import pytest

from app.modules.business.logo import MAX_BYTES, check_image
from app.modules.business.signature import check_image as check_signature
from platform_common.errors import Invalid

from .signature_images import b64, jpeg, png


def test_a_png_and_a_jpeg_are_read_from_their_own_bytes():
    assert check_image(b64(png(400, 400)))[::2] == ("image/png", 400)
    kind, data, width, height = check_image(b64(jpeg(720, 360)))
    assert (kind, width, height, data) == ("image/jpeg", 720, 360, jpeg(720, 360))
    assert check_image("data:image/png;base64," + b64(png(64, 64)))[0] == "image/png"


@pytest.mark.parametrize("raw, code", [
    ("", "logo_missing"),
    (None, "logo_missing"),
    ("@@not base64@@", "logo_unreadable"),
    (b64(b"GIF89a" + b"\x00" * 20), "logo_type"),
    (b64(b"<svg xmlns='http://www.w3.org/2000/svg'/>"), "logo_type"),
    (b64(b"%PDF-1.7"), "logo_type"),
    (b64(b"\x89PNG\r\n\x1a\n" + b"\x00" * 40), "logo_unreadable"),  # no IHDR
    (b64(b"\xff\xd8\xff\xe0\x00\x02\xff\xda"), "logo_unreadable"),  # a scan before any frame
    (b64(png(801, 400)), "logo_dimensions"),
    (b64(png(400, 401)), "logo_dimensions"),
    (b64(png(64, 15)), "logo_dimensions"),
    (b64(png(203, 360)), "logo_shape"),  # #760: a portrait photo
    (b64(png(89, 100)), "logo_shape"),
    (b64(png(401, 100)), "logo_shape"),
    (b64(jpeg(300, 400)), "logo_shape"),
    (b64(png(64) + b"\x00" * MAX_BYTES), "logo_too_large"),
])
def test_anything_else_is_refused_with_a_plain_code(raw, code):
    with pytest.raises(Invalid) as e:
        check_image(raw)
    assert e.value.code == code


@pytest.mark.parametrize("width, height", [(400, 400), (90, 100), (400, 100), (720, 360), (16, 16)])
def test_a_square_or_wide_logo_is_taken(width, height):  # #760
    assert check_image(b64(png(width, height)))[2:] == (width, height)


def test_a_logo_may_be_larger_and_squarer_than_a_signature():
    square = b64(png(400, 400))
    assert check_image(square)[2:] == (400, 400)
    with pytest.raises(Invalid) as e:
        check_signature(square)
    assert e.value.code == "signature_dimensions"
    big = b64(png(64, 64) + b"\x00" * (75 * 1024))
    assert check_image(big)[0] == "image/png"
    with pytest.raises(Invalid) as e:
        check_signature(big)
    assert e.value.code == "signature_too_large"
