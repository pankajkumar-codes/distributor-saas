"""Cutting where a sign-up came from down to short tags (service/came_from.py): no database."""

import pytest

from app.modules.identity.service.came_from import clean, host, tag


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Google", "google"),
        (" Diwali Sale 2026 ", "diwali-sale-2026"),
        ("cpc", "cpc"),
        ("news_letter.v2+x", "news_letter.v2+x"),
        ("", None),
        (None, None),
        ("<script>", None),
        ("a" * 61, None),
        ("-leading-dash", None),
        ("दिवाली", None),
    ],
)
def test_tag(raw, expected):
    assert tag(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("https://www.google.com/search?q=gst+invoice", "google.com"),
        ("android-app://com.google.android.gm/", "com.google.android.gm"),  # the Gmail app on Android
        ("t.co", "t.co"),
        ("l.facebook.com", "l.facebook.com"),
        ("HTTPS://YouTube.com:443/watch?v=1", "youtube.com"),
        ("https://www.kartaa.co.in/", None),
        ("https://team.kartaa.co.in/x", None),
        ("kartaa.co.in", None),
        ("notkartaa.co.in", "notkartaa.co.in"),
        ("localhost", None),
        ("127.0.0.1", None),
        ("javascript:alert(1)", None),
        ("", None),
        (None, None),
    ],
)
def test_host(raw, expected):
    assert host(raw) == expected


def test_clean_keeps_only_known_starts_and_drops_what_does_not_fit():
    came = clean("Google", "CPC", "x" * 200, "https://www.google.co.in/", "invoices")
    assert (came.source, came.medium, came.campaign, came.referrer, came.start) == (
        "google",
        "cpc",
        None,
        "google.co.in",
        "invoices",
    )
    assert clean(None, None, None, None, "elsewhere").empty()
