"""Sorting a refresh into the fixed usage groups (#808): no database."""

import pytest

from app.modules.identity.service.usage import CHANNELS, OSES, groups


@pytest.mark.parametrize(
    ("via", "ua", "expected"),
    [
        (None, "Mozilla/5.0 (Linux; Android 14; Pixel 8) Chrome/131.0 Mobile Safari/537.36", ("phone_browser", "android")),
        ("browser", "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Safari/604.1", ("phone_browser", "ios")),
        (None, "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36", ("computer_browser", "windows")),
        (None, "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Safari/605.1.15", ("computer_browser", "mac")),
        (None, "Mozilla/5.0 (X11; Linux x86_64) Chrome/131.0", ("computer_browser", "other")),
        (None, None, ("computer_browser", "other")),
        ("installed", "Mozilla/5.0 (Linux; Android 14) Chrome/131.0 Mobile", ("installed", "android")),
        ("installed", "Mozilla/5.0 (Windows NT 10.0) Chrome/131.0", ("installed", "windows")),
        ("android_app", "Mozilla/5.0 (Linux; Android 14; wv) Chrome/131.0 Mobile", ("android_app", "android")),
        ("<script>", "Mozilla/5.0 (Linux; Android 14)", ("phone_browser", "android")),
    ],
)
def test_groups(via, ua, expected):
    assert groups(via, ua) == expected


def test_every_answer_is_one_of_the_fixed_groups():
    for via in (None, "", "browser", "installed", "android_app", "x" * 20):
        for ua in (None, "", "Android", "iPad", "Windows", "Macintosh", "a" * 5000):
            channel, os = groups(via, ua)
            assert channel in CHANNELS and os in OSES
