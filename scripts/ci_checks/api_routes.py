#!/usr/bin/env python3
"""API Gateway routes must let the browser's CORS preflight through (#663).

An `ANY` (or `OPTIONS`) route in infra/modules/api/main.tf also matches the browser's OPTIONS preflight, so API
Gateway sends it to the JWT authorizer or the app instead of answering it from `cors_configuration`, and the
browser blocks every JSON request. This check fails if a route key uses ANY or OPTIONS, or if a method that
app/openapi.json uses under /api/v1/auth, /api/v1/public or the rest of /api has no route.

    python scripts/ci_checks/api_routes.py [main.tf] [openapi.json]
"""

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUBLIC_PREFIXES = ("/api/v1/auth/", "/api/v1/public/")
METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


def _methods(tf: str, name: str) -> set[str]:
    m = re.search(rf"^\s*{name}\s*=\s*\[([^\]]*)\]", tf, re.M)
    if not m:
        raise SystemExit(f"api_routes: no `{name} = [...]` list in the API module")
    return set(re.findall(r'"([A-Z]+)"', m.group(1)))


def problems(tf: str, openapi: dict) -> list[str]:
    found: list[str] = []
    for key in re.findall(r'"((?:ANY|OPTIONS) /[^"]*)"', tf):
        found.append(f"route {key!r} matches the CORS preflight; list the methods instead")
    public, private = _methods(tf, "public_methods"), _methods(tf, "authenticated_methods")
    if {"ANY", "OPTIONS"} & (public | private):
        found.append("public_methods or authenticated_methods names ANY or OPTIONS")
    for path, item in openapi.get("paths", {}).items():
        for method in (m for m in item if m in METHODS):
            have = public if path.startswith(PUBLIC_PREFIXES) else private
            if path == "/api/v1/health" and method == "get":
                continue
            if method.upper() not in have:
                found.append(f"{method.upper()} {path} has no API Gateway route")
    return found


def main(argv: list[str]) -> int:
    tf_path = Path(argv[1]) if len(argv) > 1 else ROOT / "infra/modules/api/main.tf"
    api_path = Path(argv[2]) if len(argv) > 2 else ROOT / "app/openapi.json"
    found = problems(tf_path.read_text(encoding="utf-8"), json.loads(api_path.read_text(encoding="utf-8")))
    if found:
        print("api_routes: " + "\n  ".join(["API Gateway routes would block the browser:", *found]), file=sys.stderr)
        return 1
    print("api_routes: no ANY/OPTIONS routes; every API method has a route")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
