"""The two web addresses that sign people in (D-187): the site, for customers, and the team address, for the people who
run Kartaa. Each has its own exact origin and its own refresh cookie, so both can be signed in in one browser, and an
account of one kind is refused on the other exactly like a wrong password.

APP_ORIGIN and TEAM_ORIGIN are set by Terraform. Without TEAM_ORIGIN nobody can sign in as a company account.
"""

import os
from dataclasses import dataclass

from fastapi import Request

from platform_common.auth import debug_env
from platform_common.errors import Deny


@dataclass(frozen=True)
class Site:
    staff: bool
    cookie: str
    origin_env: str
    # Debug only: the dev server answers on both local names, and a browser sends whichever the address bar has.
    local_origins: tuple[str, ...]

    def origins(self) -> tuple[str, ...]:
        configured = os.environ.get(self.origin_env)  # outside debug this is the one exact origin
        return (configured,) if configured else (self.local_origins if debug_env() else ())


APP = Site(False, "__Secure-rt", "APP_ORIGIN", ("http://localhost:5173", "http://127.0.0.1:5173"))
TEAM = Site(True, "__Secure-rt-team", "TEAM_ORIGIN", ("http://localhost:5174", "http://127.0.0.1:5174"))


def site_of(request: Request) -> Site:
    """The site a browser's request came from. Any other origin, or none, is refused."""
    origin = request.headers.get("origin")
    for site in (APP, TEAM):
        if origin and origin in site.origins():
            return site
    raise Deny("session_invalid")


def is_team(request: Request) -> bool:
    """For the routes that set no cookie and so take requests with no Origin: only the team's own origin counts."""
    return request.headers.get("origin") in TEAM.origins()


def team_origin() -> str:
    origins = TEAM.origins()
    if not origins:
        raise RuntimeError("TEAM_ORIGIN is not set")
    return origins[0].rstrip("/")
