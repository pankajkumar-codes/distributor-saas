"""Public-site visit counts for the team's Acquisition dashboard (D-196).

One count per page load of a public page: the landing page (landing/site.js) and the app's sign-in and sign-up pages
(web/src/auth/visit.ts) call POST /api/v1/auth/visit. Kept: the India date, the page (fixed list), the sending site's
host name (or nothing) and phone or computer. Not kept: IP, cookie, User-Agent, any person. A failure or a refused
value never answers with an error: the page has nothing to do with the answer.
"""

import logging
from datetime import date, timedelta

from sqlalchemy import text

from platform_common import rate
from platform_common.errors import RateLimited
from platform_common.uow import Principal, unit_of_work

from .came_from import host
from .usage import os_group

log = logging.getLogger(__name__)

PAGES = ("/", "/signup", "/signin", "/help", "/privacy", "/terms")
PER_IP_PER_HOUR = 300  # a person clicking around; more is a script, and is simply not counted
HOUR = timedelta(hours=1)


def device(user_agent: str | None) -> str:
    return "phone" if os_group(user_agent) in ("android", "ios") else "computer"


def count(page: str | None, referrer: str | None, user_agent: str | None, ip: str, today: date, request_id: str) -> None:
    if page not in PAGES:
        return
    try:
        rate.hit(rate.bucket("visit:ip", ip), PER_IP_PER_HOUR, HOUR)
    except RateLimited:
        return
    try:
        with unit_of_work(Principal(user_sub=None, request_id=request_id)) as uow:
            uow.tx.execute(
                text("select identity.auth_count_visit(:d, :p, :r, :v)"),
                {"d": today, "p": page, "r": host(referrer) or "", "v": device(user_agent)},
            )
    except Exception:  # statistics only
        log.exception("count_visit failed", extra={"request_id": request_id})
