"""Where a new customer came from, kept once at sign-up for the team's Acquisition dashboard.

The web app sends what the sign-up link carried (web/src/auth/cameFrom.ts): the campaign tags utm_source, utm_medium
and utm_campaign, the host name of the site that sent the person, and the "Start with" card they picked. Each value
is cut down to a short tag here. A value that doesn't fit is dropped, never refused: where someone came from must
never stop a sign-up. Our own addresses are not a referrer (the landing page passes on the real one).
"""

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

_TAG = re.compile(r"^[a-z0-9][a-z0-9._+-]{0,59}$")
_HOST = re.compile(r"^[a-z0-9]([a-z0-9-]{0,62}\.)+[a-z]{2,24}$")
_STARTS = {"gst", "invoices", "both", "marketplace"}
OWN_DOMAIN = "kartaa.co.in"


@dataclass(frozen=True)
class CameFrom:
    source: str | None = None
    medium: str | None = None
    campaign: str | None = None
    referrer: str | None = None
    start: str | None = None

    def empty(self) -> bool:
        return not any((self.source, self.medium, self.campaign, self.referrer, self.start))


def tag(raw: str | None) -> str | None:
    """A campaign tag in lower case, spaces as '-'; None when it doesn't fit."""
    if not raw:
        return None
    value = re.sub(r"\s+", "-", raw.strip().lower())
    return value if _TAG.match(value) else None


def host(raw: str | None) -> str | None:
    """The host name alone, from a host or a full address; without 'www.'; None for our own or an unusable one."""
    if not raw:
        return None
    value = raw.strip().lower()[:300]
    if "//" in value:
        value = urlsplit(value).hostname or ""
    value = value.split("/")[0].split(":")[0].rstrip(".")
    if value.startswith("www."):
        value = value[4:]
    if len(value) > 253 or not _HOST.match(value):
        return None
    if value == OWN_DOMAIN or value.endswith("." + OWN_DOMAIN):
        return None
    return value


def clean(
    source: str | None, medium: str | None, campaign: str | None, referrer: str | None, start: str | None
) -> CameFrom:
    return CameFrom(
        source=tag(source),
        medium=tag(medium),
        campaign=tag(campaign),
        referrer=host(referrer),
        start=start if start in _STARTS else None,
    )
