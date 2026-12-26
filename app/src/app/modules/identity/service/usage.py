"""How customers open Kartaa (issue #808, D-184): fixed groups only.

The web app says how it is running in the refresh URL (`?via=browser|installed|android_app`, web/src/auth/usage.ts).
The kind of device comes from the User-Agent, read here and thrown away: only the group is passed on, never the
string itself. A browser on Android or iPhone is a phone browser; any other browser is a computer browser. An iPad
that asks for desktop pages reads as a Mac, and a missing or unknown `via` reads as a browser.
"""

import re

CHANNELS = ("computer_browser", "phone_browser", "installed", "android_app")
OSES = ("android", "ios", "windows", "mac", "other")

_VIA = {"browser", "installed", "android_app"}


def os_group(user_agent: str | None) -> str:
    ua = (user_agent or "")[:512]
    if re.search(r"Android", ua):
        return "android"
    if re.search(r"iPhone|iPad|iPod", ua):
        return "ios"
    if re.search(r"Windows", ua):
        return "windows"
    if re.search(r"Macintosh|Mac OS X", ua):
        return "mac"
    return "other"


def channel_group(via: str | None, os: str) -> str:
    v = via if via in _VIA else "browser"
    if v != "browser":
        return v
    return "phone_browser" if os in ("android", "ios") else "computer_browser"


def groups(via: str | None, user_agent: str | None) -> tuple[str, str]:
    """(channel, os), each one of CHANNELS and OSES."""
    os = os_group(user_agent)
    return channel_group(via, os), os
